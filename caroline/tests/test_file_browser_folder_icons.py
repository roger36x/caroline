"""文件查看器已移除目录树，保留原创素材及授权记录，不删除共享资源。"""
from pathlib import Path
import hashlib
import struct

ROOT = Path(__file__).resolve().parents[2]
FRONT = ROOT / 'frontend'
HTML = (FRONT / 'pages/file-browser.html').read_text(encoding='utf-8')
ICONS = {
    'file-browser-folder-closed-original-34d18b546b71.png': '34d18b546b71d7e2c08a543e7b4f63fe3aef79d1795959f86bf5963ff19dd2f0',
    'file-browser-folder-open-original-615e0fce22fa.png': '615e0fce22fafccaecd1cea4bd6ed659e5366206e1456ffa7bf8034641abc290',
    'file-browser-document-original-d8bd1e3d7169.png': 'd8bd1e3d716928fce1827bcab3f77fc10796df1efb4c26ef722bbe87f58dc2a9',
}


def test_reviewed_original_assets_and_sources_remain_available():
    license_text = (FRONT / 'vendor/ICONS-LICENSE.txt').read_text(encoding='utf-8')
    for name, digest in ICONS.items():
        data = (FRONT / 'icons' / name).read_bytes()
        assert struct.unpack('>II', data[16:24]) == (512, 512)
        assert hashlib.sha256(data).hexdigest() == digest
        assert (FRONT / 'icons' / name.replace('.png', '.svg')).is_file()
        assert '/icons/' + name not in HTML
        assert name in license_text
    assert 'Desktron 原创文件图标' in license_text


def test_viewer_no_longer_loads_tree_artwork():
    assert 'folder-icon' not in HTML
    assert 'tree-row' not in HTML
    assert 'cdn-icons-png.flaticon.com' not in HTML
