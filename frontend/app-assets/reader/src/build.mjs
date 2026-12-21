// 内置阅读器（foliate-js + pdfjs-dist）静态资源打包。产物不入 git。
import * as esbuild from "esbuild";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const OUT = process.argv[2];
if (!OUT) {
  console.error("用法: node build.mjs <输出目录>");
  process.exit(1);
}
const HERE = path.dirname(fileURLToPath(import.meta.url));
const DEPS = path.resolve(HERE, "../..", "node_modules");
fs.mkdirSync(OUT, { recursive: true });

await esbuild.build({
  entryPoints: [path.join(HERE, "entry.js")],
  outfile: path.join(OUT, "app.bundle.js"),
  bundle: true,
  minify: true,
  format: "esm",
  target: ["es2022"],
  logLevel: "warning",
});

// 保留上游的 unicode-range，只打包实际引用的 WOFF2（文楷仅常规体）。
// 宋体用 Google Fonts 的 Noto Serif SC 可变分片：与思源宋体同一套字形，约 1.5 万码位、6 MiB；
// 全量思源宋体 CN 约 17 MiB，会让安装包超过静态托管的上传上限。未覆盖的字回退到系统宋体。
// 不用 local()，避免不同设备同名字体的字形和字重不一致。
const fontSheets = [
  ["@fontsource-variable/noto-serif-sc", "wght.css", "google", "OFL"],
  ["lxgw-wenkai-webfont", "lxgwwenkai-regular.css", "lxgw", "MIT"],
];
const fontDir = path.join(OUT, "fonts");
fs.mkdirSync(fontDir, { recursive: true });
const sheets = fontSheets.map(([pkg, sheet, author, notice]) => {
  const root = path.join(DEPS, pkg);
  const src = path.join(root, sheet);
  // 上游有的不给 url() 加引号；统一成带引号的同目录相对路径。
  const css = fs.readFileSync(src, "utf8")
    .replace(/url\((?!['"])(\.\/[^)]+)\)/g, 'url("$1")');
  if (css.includes("local(")) throw new Error(`字体样式不应引用本机字体: ${sheet}`);
  const files = [...css.matchAll(/url\(['"]\.\/((?:files\/)?[\w-]+\.woff2)['"]\)/g)];
  if (!files.length || files.length !== css.match(/url\(/g)?.length ||
      files.length !== css.match(/unicode-range:/g)?.length) {
    throw new Error(`无效的分包字体样式: ${sheet}`);
  }
  for (const [, file] of files) {
    const data = fs.readFileSync(path.join(path.dirname(src), file));
    if (data.toString("ascii", 0, 4) !== "wOF2" || data.readUInt32BE(8) !== data.length) {
      throw new Error(`损坏的字体分片: ${file}`);
    }
    fs.writeFileSync(path.join(fontDir, path.basename(file)), data);
  }
  const ofl = `OFL-${author}.txt`;
  fs.copyFileSync(path.join(HERE, ofl), path.join(fontDir, ofl));
  fs.copyFileSync(path.join(root, "LICENSE"), path.join(fontDir, `${notice}-${path.basename(pkg)}.txt`));
  return css.replaceAll("./files/", "./");
});
fs.writeFileSync(path.join(fontDir, "reader.css"), sheets.join("\n"));

// PDF.js worker 与内置文本层样式按原文件名输出，离线同源加载。
fs.copyFileSync(
  path.join(DEPS, "pdfjs-dist/build/pdf.worker.min.mjs"),
  path.join(OUT, "pdf.worker.min.mjs"),
);

// 仅拷贝 CJK/标准 cmap 与 standard_fonts 若存在，让中文 PDF 也能稳定渲染与选词。
for (const sub of ["cmaps", "standard_fonts"]) {
  const src = path.join(DEPS, "pdfjs-dist", sub);
  if (fs.existsSync(src)) {
    fs.cpSync(src, path.join(OUT, sub), { recursive: true });
  }
}

const size = (f) => (fs.statSync(path.join(OUT, f)).size / 1024 / 1024).toFixed(2) + "MB";
console.log("built ->", OUT);
for (const f of ["app.bundle.js", "pdf.worker.min.mjs"]) {
  console.log("  ", f, size(f));
}
