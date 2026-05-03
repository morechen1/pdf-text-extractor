#!/usr/bin/env python3
"""PDF文本提取工具 — 按关键词/正则表达式从PDF论文中提取完整句子，汇总输出为Markdown。"""

import io
import os
import re
import sys
from datetime import datetime

import fitz  # PyMuPDF
from tqdm import tqdm


def _setup_tesseract():
    """配置Tesseract路径，优先使用exe同目录下的便携版，否则使用系统PATH。"""
    if getattr(sys, 'frozen', False):
        exe_dir = os.path.dirname(sys.executable)
        bundled_exe = os.path.join(exe_dir, "tesseract", "tesseract.exe")
        bundled_tessdata = os.path.join(exe_dir, "tesseract", "tessdata")
        if os.path.exists(bundled_exe):
            os.environ["TESSDATA_PREFIX"] = bundled_tessdata
            return bundled_exe
    return "tesseract"


def collect_rules():
    """交互式收集匹配规则。"""
    print("=" * 60)
    print("PDF 文本提取工具")
    print("=" * 60)
    print()
    print("输入匹配规则，每行一条。支持两种格式：")
    print("  普通关键词:  糖尿病")
    print("  正则表达式:  regex:血糖\\s*\\d+\\.?\\d*\\s*mmol/L")
    print("输入空行结束。")
    print()

    rules = []
    while True:
        line = input(f"规则 {len(rules) + 1}: ").strip()
        if not line:
            if rules:
                break
            print("至少需要一条规则。")
            continue
        if line.startswith("regex:"):
            pattern = line[6:]
            try:
                re.compile(pattern)
            except re.error as e:
                print(f"  正则表达式错误: {e}，请重新输入。")
                continue
            rules.append(("regex", pattern))
        else:
            rules.append(("keyword", line))

    print(f"\n已录入 {len(rules)} 条规则:")
    for i, (t, v) in enumerate(rules, 1):
        tag = "正则" if t == "regex" else "关键词"
        print(f"  {i}. [{tag}] {v}")
    print()
    return rules


def split_sentences(text):
    """将文本按中英文句子标点分割，返回句子列表（含起止位置）。

    尽量规避误分割：小数点、p<0.05、et al.、Fig. 等常见非句子边界。
    """
    sentences = []
    # 先找到所有可能的结束位置
    potential_ends = []
    
    # 中文句子结束标点
    for m in re.finditer(r'[。！？]', text):
        potential_ends.append((m.end(), 'chinese'))
    
    # 英文问号/感叹号结束
    for m in re.finditer(r'[!?](?=\s+[A-Z一-鿿]|\s*$)', text):
        potential_ends.append((m.end(), 'english_q'))
    
    # 英文句号结束 - 检查是否不是缩写
    for m in re.finditer(r'\.(?=\s+[A-Z一-鿿])', text):
        # 检查前面是否是常见缩写
        before = text[max(0, m.start()-20):m.start()]
        # 检查是否是数字（小数点）
        if m.start() > 0 and text[m.start()-1].isdigit():
            continue
        # 检查常见缩写
        if re.search(r'\b(et al|vs|fig|eq|e\.g|i\.e|dr|mr|mrs|prof|vol|no|p)\.?$', before, re.IGNORECASE):
            continue
        potential_ends.append((m.end(), 'english_dot'))
    
    # 按位置排序
    potential_ends.sort()
    
    start = 0
    for end, _ in potential_ends:
        sentence = text[start:end].strip()
        if sentence:
            sentences.append((start, sentence))
        start = end
    
    # 最后一段
    if start < len(text):
        remainder = text[start:].strip()
        if remainder:
            sentences.append((start, remainder))
    return sentences


def find_sentence_for_match(text, match_start, match_end):
    """在文本中找到包含 match_start:match_end 位置的完整句子。"""
    sentences = split_sentences(text)
    for s_start, sentence in sentences:
        s_end = s_start + len(sentence)
        if s_start <= match_start < s_end or s_start < match_end <= s_end:
            return sentence
    # 回退：直接返回周围上下文
    ctx_start = max(0, match_start - 80)
    ctx_end = min(len(text), match_end + 80)
    return text[ctx_start:ctx_end].strip()


def extract_text_from_page(page):
    """从 PyMuPDF 页面提取文本。返回文本字符串，若元文本则返回空。"""
    text = page.get_text("text")
    if text and text.strip():
        return text.strip()
    return ""


def ocr_page(page):
    """对无文本层的页面执行OCR。返回识别出的文本。"""
    try:
        from PIL import Image
        import pytesseract
    except ImportError:
        return ""

    pytesseract.pytesseract.tesseract_cmd = _setup_tesseract()

    mat = fitz.Matrix(2, 2)  # 2x 放大提高OCR精度
    pix = page.get_pixmap(matrix=mat)
    img = Image.open(io.BytesIO(pix.tobytes("png")))
    try:
        text = pytesseract.image_to_string(img, lang="chi_sim+eng")
        return text.strip()
    except Exception:
        return ""


def process_pdf(filepath, rules):
    """处理单个PDF，返回匹配结果列表和状态。

    返回: (results, status)
      results: [(page_num, rule_type, rule_value, sentence), ...]
      status: "ok" | "ocr" | "encrypted" | "corrupt" | "ocr_failed"
    """
    results = []
    try:
        doc = fitz.open(filepath)
    except Exception:
        return results, "corrupt"

    if doc.is_encrypted:
        doc.close()
        return results, "encrypted"

    used_ocr = False
    for page_num in range(len(doc)):
        try:
            page = doc[page_num]
        except Exception:
            continue

        text = extract_text_from_page(page)
        if not text:
            text = ocr_page(page)
            if text:
                used_ocr = True
            else:
                continue

        for rule_type, rule_value in rules:
            if rule_type == "keyword":
                for m in re.finditer(re.escape(rule_value), text, re.IGNORECASE):
                    sentence = find_sentence_for_match(text, m.start(), m.end())
                    results.append((page_num + 1, "keyword", rule_value, sentence))
            else:  # regex
                try:
                    for m in re.finditer(rule_value, text, re.IGNORECASE):
                        sentence = find_sentence_for_match(text, m.start(), m.end())
                        results.append((page_num + 1, "regex", rule_value, sentence))
                except re.error:
                    pass

    doc.close()
    status = "ocr" if used_ocr else "ok"
    return results, status


def write_output(results_by_file, rules, output_path, stats):
    """将结果写入Markdown文件。"""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    lines = []
    lines.append("# PDF 文本提取报告")
    lines.append(f"**日期**: {now}")
    lines.append("**匹配规则**:")
    for t, v in rules:
        tag = "正则" if t == "regex" else "关键词"
        lines.append(f"  - [{tag}] `{v}`")
    lines.append("")
    lines.append("---")
    lines.append("")

    for fname, results in results_by_file.items():
        lines.append(f"## {fname}")
        lines.append("")
        if not results:
            lines.append("*(无匹配)*")
            lines.append("")
        else:
            for page_num, _rtype, rvalue, sentence in results:
                lines.append(
                    f"- **P{page_num}** · 匹配 `{rvalue}`: {sentence}"
                )
                lines.append("")
        lines.append("---")
        lines.append("")

    lines.append("## 统计")
    lines.append("")
    lines.append(f"- 总论文数: {stats['total']}")
    lines.append(f"- 有匹配: {stats['matched']}")
    lines.append(f"- 无匹配: {stats['no_match']}")
    lines.append(f"- 总匹配条数: {stats['total_matches']}")
    lines.append(f"- 扫描版(OCR处理): {stats['ocr']}")
    lines.append(f"- 加密文件(已跳过): {stats['encrypted']}")
    lines.append(f"- 损坏文件(已跳过): {stats['corrupt']}")
    lines.append("")

    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main():
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')

    # --- 交互配置 ---
    rules = collect_rules()

    while True:
        folder = input("PDF文件夹路径 [./论文库]: ").strip()
        if not folder:
            folder = "./论文库"
        if os.path.isdir(folder):
            break
        print(f"  路径 '{folder}' 不存在，请重新输入。")

    pdf_files = sorted(
        [f for f in os.listdir(folder) if f.lower().endswith(".pdf")]
    )
    if not pdf_files:
        print(f"文件夹 '{folder}' 中未找到PDF文件。")
        sys.exit(1)

    output_path = input("输出文件路径 [output.md]: ").strip()
    if not output_path:
        output_path = "output.md"

    print(f"\n共找到 {len(pdf_files)} 个PDF文件，开始处理...\n")

    # --- 批量处理 ---
    results_by_file = {}
    stats = {
        "total": len(pdf_files),
        "matched": 0,
        "no_match": 0,
        "total_matches": 0,
        "ocr": 0,
        "encrypted": 0,
        "corrupt": 0,
    }

    for fname in tqdm(pdf_files, desc="处理进度", unit="篇"):
        filepath = os.path.join(folder, fname)
        results, status = process_pdf(filepath, rules)

        results_by_file[fname] = results
        match_count = len(results)
        stats["total_matches"] += match_count

        if match_count > 0:
            stats["matched"] += 1
        else:
            stats["no_match"] += 1

        if status == "ocr":
            stats["ocr"] += 1
        elif status == "encrypted":
            stats["encrypted"] += 1
        elif status == "corrupt":
            stats["corrupt"] += 1

    # --- 写入输出 ---
    write_output(results_by_file, rules, output_path, stats)

    print(f"\n处理完成！结果已写入 {output_path}")
    print(f"总论文 {stats['total']} 篇，匹配 {stats['matched']} 篇，"
          f"共 {stats['total_matches']} 条匹配。")
    if stats["ocr"]:
        print(f"其中 {stats['ocr']} 篇为扫描版，已通过OCR处理。")
    if stats["encrypted"]:
        print(f"跳过 {stats['encrypted']} 篇加密文件。")
    if stats["corrupt"]:
        print(f"跳过 {stats['corrupt']} 篇损坏文件。")


if __name__ == "__main__":
    main()
