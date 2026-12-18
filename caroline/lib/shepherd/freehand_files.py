"""Structured text edits for the isolated Freehand host. No shell interpretation."""
from contextlib import contextmanager
import os
from pathlib import Path
import stat
import sys
import uuid

# The -I host loads this file by path. Resolve the platform helpers from the
# product, never the editable working directory, and restore import isolation.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    import oscompat
finally:
    sys.path.pop(0)


FIELDS = {'write': ('file_path', 'content'), 'edit': ('file_path', 'old_string', 'new_string')}
LIMIT = 8 * 1024 * 1024


def specs():
    for name, fields in FIELDS.items():
        action = ('Create or replace a UTF-8 file' if name == 'write'
                  else 'Replace exactly one occurrence of old_string with new_string in a UTF-8 file')
        yield {'type': 'function', 'name': name,
               'description': action + '. Prefer this to shell redirects. Use the workdir or a linked project, existing parent directories only.',
               'parameters': {'type': 'object', 'additionalProperties': False,
                              'properties': {key: {'type': 'string'} for key in fields},
                              'required': list(fields)}}


@contextmanager
def _parent(path, roots):
    if not path or '..' in Path(path).parts or '\x00' in path:
        raise ValueError('Invalid file path')
    target = Path.cwd() / path
    allowed = [Path.cwd(), *(Path(r) for r in roots if Path(r).is_absolute())]
    root = next((r for r in sorted(allowed, key=lambda p: len(p.parts), reverse=True)
                 if target != r and target.is_relative_to(r) and r.parent != r), None)
    if root is None:
        raise ValueError('Path outside workdir and linked projects')
    parts = target.relative_to(root).parts
    if oscompat.IS_WINDOWS:
        if any(':' in part or part.endswith((' ', '.')) or Path(part).is_reserved() for part in parts):
            raise ValueError('Invalid file path')
        parent = target.parent.resolve(strict=True)
        if parent != root.resolve(strict=True).joinpath(*parts[:-1]):
            raise ValueError('Directory links are not supported')
        yield None, parent / target.name
        return
    # Keep the directory pinned through the final replace; never follow a link.
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(root, flags)
    try:
        for part in parts[:-1]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd, target.name
    finally:
        os.close(fd)


def _version(directory, name):
    try:
        info = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > LIMIT
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError('Expected a regular, unlinked file of at most 8 MiB')
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size, info.st_mode


def apply(name, args, roots, check_cancel):
    if (name not in FIELDS or set(args) != set(FIELDS[name])
            or not all(isinstance(v, str) and '\x00' not in v for v in args.values())):
        raise ValueError('Invalid file tool parameters')
    with _parent(args['file_path'], roots) as (directory, leaf):
        before = _version(directory, leaf)
        if name == 'edit':
            if not before or not args['old_string']:
                raise ValueError('Edit requires an existing file and nonempty old_string')
            flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
            with os.fdopen(os.open(leaf, flags, dir_fd=directory), 'rb') as src:
                raw = src.read(LIMIT + 1)
            if len(raw) > LIMIT or b'\x00' in raw:
                raise ValueError('Expected a UTF-8 text file of at most 8 MiB')
            text, old = raw.decode('utf-8'), args['old_string']
            if text.count(old) != 1:
                raise ValueError('old_string must match exactly once')
            content = text.replace(old, args['new_string'], 1)
        else:
            content = args['content']
        encoded = content.encode('utf-8')
        if len(encoded) > LIMIT:
            raise ValueError('Output exceeds 8 MiB')
        tmp = '.fh-' + uuid.uuid4().hex
        if directory is None:
            tmp = leaf.with_name(tmp)
        fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=directory)
        try:
            with os.fdopen(fd, 'wb') as dst:
                dst.write(encoded)
                if before and hasattr(os, 'fchmod'):
                    os.fchmod(dst.fileno(), before[-1] & 0o777)
            if _version(directory, leaf) != before:
                raise ValueError('File changed during edit')
            check_cancel()
            os.replace(tmp, leaf, src_dir_fd=directory, dst_dir_fd=directory)
        finally:
            try:
                os.unlink(tmp, dir_fd=directory)
            except FileNotFoundError:
                pass
    return f'{name}: wrote {len(encoded)} bytes'
