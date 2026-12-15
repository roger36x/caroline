"""内置阅读器的本地落盘书架存储。

数据保存在 `<DATA_HOME>/reader/`：
  - `books/`：导入或拖入的电子书原文件（Finder 可见、方便备份；直接丢进目录也会自动识别）
  - `covers/`：提取缓存的书籍封面图
  - `library.json`：书目清单与阅读进度（原子写盘）

从工作区/关联目录直开的文件只记录路径，不重复拷贝原文件；移除书架条目时也绝不删外部文件。
"""
import hashlib
import io
import json
import os
import re
import tempfile
import threading
import time
import uuid
import zipfile

BOOK_MIME = {
    ".epub": "application/epub+zip",
    ".pdf": "application/pdf",
    ".mobi": "application/x-mobipocket-ebook",
    ".azw3": "application/vnd.amazon.ebook",
    ".kf8": "application/vnd.amazon.ebook",
    ".fb2": "application/x-fictionbook+xml",
    ".cbz": "application/vnd.comicbook+zip",
    ".txt": "text/plain; charset=utf-8",
}
COVER_MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
}
COVER_EXT_BY_CT = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}
MAX_BOOK_BYTES = 80 * 1024 * 1024
MAX_COVER_BYTES = 4 * 1024 * 1024
COVER_TONES = ("slate", "linen", "sage", "indigo")
_ID_RE = re.compile(r"^bk_[a-z0-9]{8,32}$")
_LOCK = threading.RLock()


def _root_dir(data_home):
    return os.path.join(os.path.abspath(data_home), "reader")


def books_dir(data_home):
    return os.path.join(_root_dir(data_home), "books")


def _covers_dir(data_home):
    return os.path.join(_root_dir(data_home), "covers")


def _library_path(data_home):
    return os.path.join(_root_dir(data_home), "library.json")


def _ensure_dirs(data_home):
    os.makedirs(books_dir(data_home), exist_ok=True)
    os.makedirs(_covers_dir(data_home), exist_ok=True)


def _tone_for(seed):
    h = hashlib.sha256(str(seed or "").encode("utf-8")).digest()[0]
    return COVER_TONES[h % len(COVER_TONES)]


def _ext_of(name):
    s = str(name or "").strip().lower()
    if s.endswith(".fb2.zip"):
        return ".fb2"
    if s.endswith(".epub.zip"):
        return ".epub"
    return os.path.splitext(s)[1]


def _stem_of(name):
    base = os.path.basename(str(name or "").strip())
    low = base.lower()
    if low.endswith(".fb2.zip"):
        return base[:-8] or "未命名书籍"
    if low.endswith(".epub.zip"):
        return base[:-9] or "未命名书籍"
    return os.path.splitext(base)[0] or "未命名书籍"


def _is_zip_candidate(name):
    s = str(name or "").strip().lower()
    return s.endswith(".zip") and not s.endswith(".fb2.zip")


def _is_zip_junk(path):
    parts = [p for p in str(path or "").replace("\\", "/").split("/") if p]
    return not parts or any(p == "__MACOSX" or p == ".DS_Store" or p.startswith("._") for p in parts)


def _safe_zip_relpath(path):
    norm = str(path or "").replace("\\", "/")
    if not norm or norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        return ""
    parts = [p for p in norm.split("/") if p and p != "."]
    if not parts or any(p == ".." for p in parts):
        return ""
    return "/".join(parts)


def _repack_epub_from_zip(zf, entries, strip_prefix=""):
    """将压缩包内的 EPUB 内容重打包为标准 .epub（mimetype 首项不压缩）。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        out.writestr("mimetype", b"application/epub+zip", compress_type=zipfile.ZIP_STORED)
        total = 20
        for info, rel in entries:
            target = rel[len(strip_prefix):] if strip_prefix else rel
            if not target or target.lower() == "mimetype":
                continue
            data = zf.read(info)
            total += len(data)
            if total > MAX_BOOK_BYTES * 2:
                return None, "压缩包解压后体积过大"
            out.writestr(target, data, compress_type=zipfile.ZIP_DEFLATED)
    packed = buf.getvalue()
    if len(packed) > MAX_BOOK_BYTES:
        return None, "单本文件不能超过 80 MB"
    return packed, ""


def _normalize_zip_book(filename, raw_bytes):
    """兼容 macOS WebKit 自动打包的 .epub.zip（目录型 EPUB）以及包裹单本电子书的 .zip。"""
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_bytes))
    except zipfile.BadZipFile:
        return None, None, "压缩包已损坏，无法识别为电子书"
    with zf:
        infos = zf.infolist()
        if len(infos) > 10000:
            return None, None, "压缩包内文件过多"
        entries = []
        total_size = 0
        for info in infos:
            if info.is_dir():
                continue
            rel = _safe_zip_relpath(info.filename)
            if not rel:
                return None, None, "压缩包内含不安全路径"
            if _is_zip_junk(rel):
                continue
            total_size += max(0, int(info.file_size or 0))
            if total_size > MAX_BOOK_BYTES * 2:
                return None, None, "压缩包解压后体积过大"
            entries.append((info, rel))

        if not entries:
            return None, None, "压缩包内没有可用文件"

        base = os.path.basename(str(filename or "").replace("\\", "/")).strip()
        low_base = base.lower()

        # 情况 1：根目录直接是 EPUB 结构（如被误命名为 .epub.zip 或 .zip）
        if any(rel.lower() == "meta-inf/container.xml" for _, rel in entries):
            packed, err = _repack_epub_from_zip(zf, entries)
            if err:
                return None, None, err
            out_name = base[:-4] if low_base.endswith(".epub.zip") else (os.path.splitext(base)[0] + ".epub")
            return out_name, packed, ""

        # 情况 2：单一顶层目录包裹 EPUB 结构（macOS WKWebView 拖入 .epub 目录包的典型产物）
        tops = {rel.split("/", 1)[0] for _, rel in entries if "/" in rel}
        if len(tops) == 1 and all("/" in rel for _, rel in entries):
            top = next(iter(tops))
            prefix = top + "/"
            if any(rel[len(prefix):].lower() == "meta-inf/container.xml" for _, rel in entries):
                packed, err = _repack_epub_from_zip(zf, entries, strip_prefix=prefix)
                if err:
                    return None, None, err
                if low_base.endswith(".epub.zip"):
                    out_name = base[:-4]
                elif top.lower().endswith(".epub"):
                    out_name = top
                else:
                    out_name = os.path.splitext(base)[0] + ".epub"
                return out_name, packed, ""

        # 情况 3：压缩包内包裹了单本受支持的电子书文件（如 .epub / .pdf / .txt）
        books = [(info, rel) for info, rel in entries if _ext_of(os.path.basename(rel)) in BOOK_MIME]
        if len(books) == 1:
            info, rel = books[0]
            if info.file_size > MAX_BOOK_BYTES:
                return None, None, "单本文件不能超过 80 MB"
            return os.path.basename(rel), zf.read(info), ""

        return None, None, "压缩包内未找到可识别的电子书（支持 EPUB/PDF/MOBI/TXT）"


def _pack_epub_dir(dir_path):
    """将 macOS 目录型 .epub 包打包为标准 .epub 字节流。"""
    if not os.path.isfile(os.path.join(dir_path, "META-INF", "container.xml")):
        return None, "目录不是有效的 EPUB 包（缺少 META-INF/container.xml）"
    buf = io.BytesIO()
    total = 20
    with zipfile.ZipFile(buf, "w") as out:
        out.writestr("mimetype", b"application/epub+zip", compress_type=zipfile.ZIP_STORED)
        for root, dirs, files in os.walk(dir_path, followlinks=False):
            dirs[:] = sorted(d for d in dirs if d != "__MACOSX" and not d.startswith("."))
            for fn in sorted(files):
                if fn == ".DS_Store" or fn.startswith("._"):
                    continue
                fp = os.path.join(root, fn)
                if os.path.islink(fp) or not os.path.isfile(fp):
                    continue
                rel = os.path.relpath(fp, dir_path).replace(os.sep, "/")
                if rel.lower() == "mimetype":
                    continue
                try:
                    with open(fp, "rb") as f:
                        data = f.read(MAX_BOOK_BYTES + 1)
                except OSError:
                    return None, "无法读取 EPUB 包内文件"
                total += len(data)
                if total > MAX_BOOK_BYTES * 2:
                    return None, "单本文件不能超过 80 MB"
                out.writestr(rel, data, compress_type=zipfile.ZIP_DEFLATED)
    packed = buf.getvalue()
    if len(packed) > MAX_BOOK_BYTES:
        return None, "单本文件不能超过 80 MB"
    return packed, ""


def _safe_filename(name):
    base = os.path.basename(str(name or "").replace("\\", "/")).strip()
    base = re.sub(r"[\x00-\x1f/\\:<>\"|?*]+", "_", base).strip(" .")
    ext = _ext_of(base)
    if ext not in BOOK_MIME:
        return None
    stem = _stem_of(base)[:120].strip(" .") or "book"
    return stem + ext


def _read_lib(data_home):
    path = _library_path(data_home)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("books"), list):
            return data
    except Exception:
        pass
    return {"version": 1, "books": []}


def _write_lib(data_home, data):
    _ensure_dirs(data_home)
    root = _root_dir(data_home)
    path = _library_path(data_home)
    fd, tmp = tempfile.mkstemp(prefix=".library-", suffix=".json", dir=root)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _valid_id(bid):
    return isinstance(bid, str) and bool(_ID_RE.fullmatch(bid))


def _sync_books_dir(data_home, data):
    """扫描 books/ 目录，自动收录用户直接放进来的书并清理已手动删掉的条目。"""
    bdir = books_dir(data_home)
    os.makedirs(bdir, exist_ok=True)
    disk = {}
    try:
        for entry in os.scandir(bdir):
            if entry.name.startswith(".") or not entry.is_file(follow_symlinks=False):
                continue
            ext = _ext_of(entry.name)
            if ext not in BOOK_MIME:
                continue
            try:
                st = entry.stat()
            except OSError:
                continue
            if st.st_size <= 0 or st.st_size > MAX_BOOK_BYTES:
                continue
            disk[entry.name] = st
    except OSError:
        return False

    changed = False
    kept = []
    seen_files = set()
    for row in data.get("books") or []:
        if not isinstance(row, dict) or not _valid_id(row.get("id")):
            changed = True
            continue
        if row.get("source") == "library":
            fn = row.get("filename") or ""
            if fn not in disk:
                _remove_cover_file(data_home, row.get("cover") or "")
                changed = True
                continue
            seen_files.add(fn)
            if row.get("size") != disk[fn].st_size:
                row["size"] = disk[fn].st_size
                changed = True
        kept.append(row)

    for fn, st in sorted(disk.items(), key=lambda kv: kv[1].st_mtime, reverse=True):
        if fn in seen_files:
            continue
        ext = _ext_of(fn)
        ts = int(st.st_mtime * 1000)
        bid = "bk_" + uuid.uuid4().hex[:12]
        kept.append({
            "id": bid,
            "source": "library",
            "filename": fn,
            "root": "",
            "path": "",
            "title": _stem_of(fn),
            "author": "",
            "ext": ext.lstrip("."),
            "size": st.st_size,
            "cover": "",
            "cover_tone": _tone_for(fn),
            "location": None,
            "fraction": 0.0,
            "chapter": "",
            "added_at": ts,
            "updated_at": ts,
        })
        changed = True

    if changed:
        data["books"] = kept
    return changed


def _remove_cover_file(data_home, cover_name):
    if not cover_name or "/" in cover_name or "\\" in cover_name or cover_name.startswith("."):
        return
    try:
        os.unlink(os.path.join(_covers_dir(data_home), cover_name))
    except OSError:
        pass


def _public_row(row):
    out = dict(row)
    out["has_cover"] = bool(row.get("cover"))
    return out


def list_books(data_home):
    with _LOCK:
        _ensure_dirs(data_home)
        data = _read_lib(data_home)
        if _sync_books_dir(data_home, data):
            _write_lib(data_home, data)
        rows = sorted(
            data["books"],
            key=lambda r: (r.get("updated_at") or 0, r.get("added_at") or 0),
            reverse=True,
        )
        return {
            "books": [_public_row(r) for r in rows],
            "books_dir": books_dir(data_home),
        }


def import_book(data_home, filename, raw_bytes):
    if not raw_bytes:
        return None, "文件内容为空"
    if len(raw_bytes) > MAX_BOOK_BYTES:
        return None, "单本文件不能超过 80 MB"
    if _is_zip_candidate(filename):
        filename, raw_bytes, err = _normalize_zip_book(filename, raw_bytes)
        if err:
            return None, err
    safe = _safe_filename(filename)
    if not safe:
        return None, "不支持的电子书格式"

    with _LOCK:
        _ensure_dirs(data_home)
        data = _read_lib(data_home)
        _sync_books_dir(data_home, data)

        bdir = books_dir(data_home)
        now = int(time.time() * 1000)

        # 同名同大小已存在时直接复用，不重复落第二份副本
        for row in data["books"]:
            if row.get("source") == "library" and row.get("filename") == safe and row.get("size") == len(raw_bytes):
                row["updated_at"] = now
                _write_lib(data_home, data)
                return _public_row(row), ""

        target_name = safe
        stem, ext = os.path.splitext(safe)
        idx = 2
        while os.path.exists(os.path.join(bdir, target_name)):
            target_name = f"{stem}-{idx}{ext}"
            idx += 1

        dest = os.path.join(bdir, target_name)
        fd, tmp = tempfile.mkstemp(prefix=".import-", suffix=ext, dir=bdir)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(raw_bytes)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, dest)
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass

        row = {
            "id": "bk_" + uuid.uuid4().hex[:12],
            "source": "library",
            "filename": target_name,
            "root": "",
            "path": "",
            "title": _stem_of(safe),
            "author": "",
            "ext": _ext_of(safe).lstrip("."),
            "size": len(raw_bytes),
            "cover": "",
            "cover_tone": _tone_for(target_name),
            "location": None,
            "fraction": 0.0,
            "chapter": "",
            "added_at": now,
            "updated_at": now,
        }
        data["books"].insert(0, row)
        _write_lib(data_home, data)
        return _public_row(row), ""


def import_local_path(data_home, file_path):
    """从本机绝对路径导入电子书到 books/（供 Tauri 原生文件拖拽使用）。"""
    raw_path = str(file_path or "").strip()
    if not raw_path or not os.path.isabs(raw_path):
        return None, "需要本机绝对路径"
    real = os.path.realpath(raw_path)
    base = os.path.basename(real)
    if os.path.isdir(real):
        if not base.lower().endswith(".epub"):
            return None, "文件不存在或不是普通文件"
        packed, err = _pack_epub_dir(real)
        if err:
            return None, err
        return import_book(data_home, base, packed)
    if not os.path.isfile(real):
        return None, "文件不存在或不是普通文件"
    if not (_safe_filename(base) or _is_zip_candidate(base)):
        return None, "不支持的电子书格式"
    try:
        st = os.stat(real)
    except OSError:
        return None, "无法读取文件信息"
    if st.st_size <= 0:
        return None, "文件内容为空"
    if st.st_size > MAX_BOOK_BYTES:
        return None, "单本文件不能超过 80 MB"
    try:
        with open(real, "rb") as f:
            raw_bytes = f.read(MAX_BOOK_BYTES + 1)
    except OSError:
        return None, "无法读取文件内容"
    if len(raw_bytes) > MAX_BOOK_BYTES:
        return None, "单本文件不能超过 80 MB"
    return import_book(data_home, base, raw_bytes)


def register_workspace_book(data_home, root, path, base="", name="", size=0):
    clean_path = str(path or "").strip()
    if not clean_path:
        return None, "缺少文件路径"
    ext = _ext_of(name or clean_path)
    if ext not in BOOK_MIME:
        return None, "不支持的电子书格式"
    root = str(root or "").strip()
    base = str(base or "").strip()
    now = int(time.time() * 1000)

    with _LOCK:
        _ensure_dirs(data_home)
        data = _read_lib(data_home)
        for row in data["books"]:
            if (row.get("source") == "workspace"
                    and (row.get("root") or "") == root
                    and (row.get("base") or "") == base
                    and row.get("path") == clean_path):
                row["updated_at"] = now
                if size:
                    row["size"] = int(size)
                _write_lib(data_home, data)
                return _public_row(row), ""

        display = name or os.path.basename(clean_path)
        row = {
            "id": "bk_" + uuid.uuid4().hex[:12],
            "source": "workspace",
            "filename": os.path.basename(display),
            "root": root,
            "base": base,
            "path": clean_path,
            "title": _stem_of(display),
            "author": "",
            "ext": ext.lstrip("."),
            "size": int(size or 0),
            "cover": "",
            "cover_tone": _tone_for(clean_path),
            "location": None,
            "fraction": 0.0,
            "chapter": "",
            "added_at": now,
            "updated_at": now,
        }
        data["books"].insert(0, row)
        _write_lib(data_home, data)
        return _public_row(row), ""


def import_local_path(data_home, file_path):
    """从本机绝对路径导入电子书到 books/（供 Tauri 原生文件拖拽使用）。"""
    raw_path = str(file_path or "").strip()
    if not raw_path or not os.path.isabs(raw_path):
        return None, "需要本机绝对路径"
    real = os.path.realpath(raw_path)
    base = os.path.basename(real)
    if os.path.isdir(real):
        if not base.lower().endswith(".epub"):
            return None, "文件不存在或不是普通文件"
        packed, err = _pack_epub_dir(real)
        if err:
            return None, err
        return import_book(data_home, base, packed)
    if not os.path.isfile(real):
        return None, "文件不存在或不是普通文件"
    if not (_safe_filename(base) or _is_zip_candidate(base)):
        return None, "不支持的电子书格式"
    try:
        st = os.stat(real)
    except OSError:
        return None, "无法读取文件信息"
    if st.st_size <= 0:
        return None, "文件内容为空"
    if st.st_size > MAX_BOOK_BYTES:
        return None, "单本文件不能超过 80 MB"
    try:
        with open(real, "rb") as f:
            raw_bytes = f.read(MAX_BOOK_BYTES + 1)
    except OSError:
        return None, "无法读取文件内容"
    if len(raw_bytes) > MAX_BOOK_BYTES:
        return None, "单本文件不能超过 80 MB"
    return import_book(data_home, base, raw_bytes)


def update_book(data_home, bid, patch):
    if not _valid_id(bid) or not isinstance(patch, dict):
        return None, "参数无效"
    with _LOCK:
        data = _read_lib(data_home)
        row = next((r for r in data["books"] if r.get("id") == bid), None)
        if not row:
            return None, "书籍不存在"
        if isinstance(patch.get("title"), str) and patch["title"].strip():
            row["title"] = patch["title"].strip()[:200]
        if isinstance(patch.get("author"), str):
            row["author"] = patch["author"].strip()[:160]
        if "location" in patch:
            loc = patch["location"]
            if loc is None or isinstance(loc, (str, int, float)):
                row["location"] = loc[:1024] if isinstance(loc, str) else loc
        if "fraction" in patch and isinstance(patch["fraction"], (int, float)):
            row["fraction"] = max(0.0, min(1.0, float(patch["fraction"])))
        if isinstance(patch.get("chapter"), str):
            row["chapter"] = patch["chapter"].strip()[:200]
        row["updated_at"] = int(time.time() * 1000)
        _write_lib(data_home, data)
        return _public_row(row), ""


def remove_book(data_home, bid):
    if not _valid_id(bid):
        return "无效的书籍 ID"
    with _LOCK:
        data = _read_lib(data_home)
        target = next((r for r in data["books"] if r.get("id") == bid), None)
        if not target:
            return "书籍不存在"
        data["books"] = [r for r in data["books"] if r.get("id") != bid]
        _remove_cover_file(data_home, target.get("cover") or "")
        if target.get("source") == "library":
            fn = target.get("filename") or ""
            if fn and "/" not in fn and "\\" not in fn:
                try:
                    os.unlink(os.path.join(books_dir(data_home), fn))
                except OSError:
                    pass
        _write_lib(data_home, data)
        return ""


def read_book_file(data_home, bid):
    if not _valid_id(bid):
        return None
    with _LOCK:
        data = _read_lib(data_home)
        row = next((r for r in data["books"] if r.get("id") == bid), None)
    if not row or row.get("source") != "library":
        return None
    fn = row.get("filename") or ""
    if not fn or "/" in fn or "\\" in fn or fn.startswith("."):
        return None
    ab = os.path.abspath(os.path.join(books_dir(data_home), fn))
    bdir = os.path.abspath(books_dir(data_home))
    if not ab.startswith(bdir + os.sep) or not os.path.isfile(ab):
        return None
    ext = _ext_of(fn)
    ct = BOOK_MIME.get(ext)
    if not ct:
        return None
    try:
        if os.path.getsize(ab) > MAX_BOOK_BYTES:
            return None
        with open(ab, "rb") as f:
            return ct, f.read(MAX_BOOK_BYTES)
    except OSError:
        return None


def save_cover(data_home, bid, content_type, raw_bytes):
    if not _valid_id(bid):
        return "无效的书籍 ID"
    ct = str(content_type or "").split(";")[0].strip().lower()
    ext = COVER_EXT_BY_CT.get(ct)
    if not ext:
        return "不支持的封面图格式"
    if not raw_bytes or len(raw_bytes) > MAX_COVER_BYTES:
        return "封面图大小超出限制"
    with _LOCK:
        _ensure_dirs(data_home)
        data = _read_lib(data_home)
        row = next((r for r in data["books"] if r.get("id") == bid), None)
        if not row:
            return "书籍不存在"
        cdir = _covers_dir(data_home)
        old = row.get("cover") or ""
        new_name = bid + ext
        if old and old != new_name:
            _remove_cover_file(data_home, old)
        dest = os.path.join(cdir, new_name)
        fd, tmp = tempfile.mkstemp(prefix=".cover-", suffix=ext, dir=cdir)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(raw_bytes)
                f.flush()
            os.replace(tmp, dest)
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        row["cover"] = new_name
        _write_lib(data_home, data)
        return ""


def read_cover(data_home, bid):
    if not _valid_id(bid):
        return None
    with _LOCK:
        data = _read_lib(data_home)
        row = next((r for r in data["books"] if r.get("id") == bid), None)
    cover = (row or {}).get("cover") or ""
    if not cover or "/" in cover or "\\" in cover or cover.startswith("."):
        return None
    ext = os.path.splitext(cover)[1].lower()
    ct = COVER_MIME.get(ext)
    if not ct:
        return None
    ab = os.path.abspath(os.path.join(_covers_dir(data_home), cover))
    cdir = os.path.abspath(_covers_dir(data_home))
    if not ab.startswith(cdir + os.sep) or not os.path.isfile(ab):
        return None
    try:
        with open(ab, "rb") as f:
            return ct, f.read(MAX_COVER_BYTES)
    except OSError:
        return None
