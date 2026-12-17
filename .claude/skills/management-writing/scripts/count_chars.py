#!/usr/bin/env python3
"""统计管理写作草稿的篇幅。

规则：去掉 Markdown 标记、取数附注之后，每个汉字和全角标点算 1 字，半角标点不计，
每个连续的英文单词或数字串算 1 字。标题行（第一个非空行）默认不计。
只读文件，不写任何东西。
"""
import argparse
import re
import sys

NOTE_HEADINGS = ("取数与口径", "待确认清单", "Data sources and definitions", "Open items")
TOKEN = re.compile(r"[A-Za-z0-9]+(?:[.%][A-Za-z0-9]+)*%?|[^\x00-\x7f\s]")
MARKUP = re.compile(r"[#*`>|_~\-]")


def body_lines(text, include_title=False):
    out, seen_title = [], include_title
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lstrip("#* ").startswith(NOTE_HEADINGS):
            break
        if not seen_title:
            seen_title = True
            continue
        out.append(stripped)
    return out


def count(text, include_title=False):
    total = 0
    for line in body_lines(text, include_title):
        line = re.sub(r"^\d+[.、]\s*", "", line)
        line = re.sub(r"^[一二三四五六七八九十]+、", "", line)
        line = MARKUP.sub(" ", line)
        total += len(TOKEN.findall(line))
    return total


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path")
    parser.add_argument("--include-title", action="store_true")
    parser.add_argument("--min", type=int)
    parser.add_argument("--max", type=int)
    args = parser.parse_args(argv)
    with open(args.path, encoding="utf-8") as fh:
        n = count(fh.read(), args.include_title)
    print(n)
    if (args.min is not None and n < args.min) or (args.max is not None and n > args.max):
        print(f"超出范围：{args.min}–{args.max}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
