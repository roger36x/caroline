---
name: chart-report
description: Generate clean, high-resolution data charts with matplotlib and reliably embed them into Caroline artifact Markdown previews or Feishu docs. Use when producing visual reports from metrics, spreadsheets, or operational audits.
---

# chart-report

Build readable, publication-quality charts with Python `matplotlib` and embed them reliably in local Caroline Markdown artifacts or Feishu documents, avoiding missing Python packages, broken CJK glyphs, overlapping labels, and broken image links.

## 1. Environment and Font Discovery

The default `python3` in an agent runtime may not have `matplotlib` installed. Run the probe script first and execute plotting scripts with the Python interpreter and CJK font it reports:

```bash
python3 .claude/skills/chart-report/scripts/chart_env.py --check
```

The script probes candidate Python binaries (`python3`, Homebrew Python, system Python) for `matplotlib` and selects an available CJK sans-serif font (`Hiragino Sans GB`, `PingFang SC`, `Heiti TC`, `Noto Sans CJK SC`, `Microsoft YaHei`, etc.). If no interpreter has `matplotlib`, report the missing dependency clearly rather than falling back to crude ASCII plots.

## 2. Charting and Layout Rules

Reuse `apply_report_style()` from `scripts/chart_env.py` and follow these mandatory rules:

- **Canvas and resolution**: White background, `dpi=220`, single chart (`~11.5×4.8` in) or two-panel side-by-side layout (`~13.2×4.9` in). Keep series count low and legible.
- **Low-noise styling**: Hide top and right spines, keep subtle horizontal gridlines only (vertical gridlines for horizontal bars), and set `axes.unicode_minus = False`.
- **Separate measurements from projections**: Plot measured series as solid lines; plot forecasts or projections as dashed lines with an explicit "Projection / Not Measured" label. Never sum incompatible units into a single unlabeled total.
- **Direct labeling and provenance**: Annotate key peaks, threshold lines, and bar values directly on the chart; include data source, time window, and granularity in the footer.
- **Mandatory visual inspection**: Open every generated or edited PNG with an image-reading tool and check for clipped labels, legend overlap, colliding annotations, or bad tick formatting before delivery.

## 3. Embedding in Caroline Local Artifacts

Write the report and its images into the assistant's artifact directory (see `caroline-artifact dir`). Put images in a subdirectory next to the report and reference them by a path relative to the report file:

```markdown
![Chart 1: 7-day trend](./report-charts/01-cpu-7d.png)
```

Caroline's Markdown preview resolves relative paths against the report's directory, so the references keep working when the report and its image folder are moved or copied together. Do not use internal Caroline addresses such as `/workbench/view?...`; reports written that way lose their images outside Caroline.

## 4. Embedding in Feishu Docs (Requires User Approval)

Creating or modifying Feishu documents is an external write action and requires explicit user approval first. Follow this verified workflow:

1. **Write clean structure first**: Create the body with `lark-cli docs +create --as user` using concise summaries, callouts, and compact tables instead of walls of bullet text, and inspect `warnings` in the response.
2. **Upload and position local images reliably**: If `@./...` local image syntax in `docs +create` degrades with `Invalid resource token`, or when adding images to an existing document, use the two-step upload flow:
   - Upload via `lark-cli docs +media-insert --as user --doc <doc_id> --file <cwd-relative-png> --align center --caption "<caption text>"` and capture the returned `block_id`;
   - Move into place via `lark-cli docs +update --as user --doc <doc_id> --command block_move_after --block-id <anchor_block_id> --src-block-ids <image_block_id>`.
3. **Mandatory post-write verification**: Run `lark-cli docs +fetch --as user --doc <doc_id> --detail with-ids` to verify every `<img>` block carries a valid uploaded `src` token and appears in the intended section order before sharing the link.

## 5. Concise Report Writing

Lead with the conclusion and key numbers. Pair each chart with at most 2–3 sentences or a compact comparison table rather than repeating figures already labeled on the chart. Put data definitions, missing items, and projection assumptions in a dedicated limitations section.
