"""
北森题库 docx 解析脚本（本地运行）
- 遍历文档元素流（段落文本 + inline 图片），保持顺序
- 状态机切块：题号行(^\d+$) → 题干 → 选项(A:/B:...) → 正确答案:X → 解析:...
- 选项为纯图片（图形推理）时 options 为空，图片按顺序对应 A,B,C,D,E...
- 产出: out/questions_<slug>.json + out/images/<slug>/<n>_<i>.png
"""
import docx
import json
import re
import sys
import os
from docx.oxml.ns import qn

SRC = r"D:/Desktop/纯情小洛克的学习/北森题库"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")

FILES = [
    ("北森言语理解（可搜带解析）.docx", "verbal", "言语理解"),
    ("北森图形推理题（可搜带解析）.docx", "figure", "图形推理"),
    ("北森图表分析（可搜带解析）.docx", "chart", "图表分析"),
]

OPT_RE = re.compile(r"^([A-E])\s*[:：]\s*(.*)$")
ANS_RE = re.compile(r"^正确答案\s*[:：]?\s*([A-E])")
ANA_RE = re.compile(r"^解析\s*[:：]?\s*(.*)$")
NUM_RE = re.compile(r"^\d{1,3}$")


def iter_body(doc):
    """按文档流顺序产出 ('text', str) 或 ('image', blob)"""
    body = doc.element.body
    part = doc.part
    for child in body.iterchildren():
        if child.tag == qn('w:p'):
            # 提取该段落中的图片（按顺序）
            blips = child.findall('.//' + qn('a:blip'))
            for blip in blips:
                rid = blip.get(qn('r:embed'))
                if rid and rid in part.related_parts:
                    yield ('image', part.related_parts[rid].blob)
            text = ''.join(node.text or '' for node in child.findall('.//' + qn('w:t')))
            text = text.strip()
            if text:
                yield ('text', text)


def clean(s):
    s = s.replace('\u00a0', ' ').strip()
    s = re.sub(r'^[口○●·\s]+', '', s)  # OCR 噪声
    return s.strip()


def parse_doc(path, slug, label):
    doc = docx.Document(path)
    stream = list(iter_body(doc))
    img_dir = os.path.join(OUT, "images", slug)
    os.makedirs(img_dir, exist_ok=True)
    img_count = 0

    questions = []
    cur = None
    mode = None  # stem / options / analysis

    def flush():
        nonlocal cur
        if cur and cur.get('stem'):
            questions.append(cur)
        cur = None

    for kind, val in stream:
        if kind == 'image':
            if cur is not None:
                img_count += 1
                fname = f"{cur['no']}_{img_count}.png"
                with open(os.path.join(img_dir, fname), 'wb') as f:
                    f.write(val)
                cur.setdefault('images', []).append(fname)
            continue

        text = clean(val)
        if not text:
            continue

        m_ans = ANS_RE.match(text)
        m_ana = ANA_RE.match(text)
        m_opt = OPT_RE.match(text)

        if cur is None:
            # 尚未开始题目：可能是题号行或前置说明
            if NUM_RE.match(text):
                cur = {'no': int(text), 'stem': '', 'options': [], 'images': [],
                       'answer': '', 'analysis': '', 'category': label}
                mode = 'stem'
            continue

        if NUM_RE.match(text):
            # 新题开始（题号不大于当前+50，防正文数字误判）
            if int(text) <= cur['no'] + 50:
                flush()
                cur = {'no': int(text), 'stem': '', 'options': [], 'images': [],
                       'answer': '', 'analysis': '', 'category': label}
                mode = 'stem'
                continue

        if m_ans:
            cur['answer'] = m_ans.group(1)
            mode = 'analysis'
            rest = text[m_ans.end():].strip()
            cur['analysis'] = rest
            continue

        if m_opt:
            letter, content = m_opt.group(1), clean(m_opt.group(2))
            cur['options'].append({'letter': letter, 'text': content})
            mode = 'options'
            continue

        if mode == 'stem':
            cur['stem'] += ('\n' if cur['stem'] else '') + text
        elif mode == 'options':
            # 选项换行续文：拼回最后一个选项
            if cur['options']:
                cur['options'][-1]['text'] += text
            else:
                cur['stem'] += ('\n' if cur['stem'] else '') + text
        elif mode == 'analysis':
            cur['analysis'] += text

    flush()
    # 清洗：去无答案/无题干题
    ok = [q for q in questions if q['stem'] and q['answer']]
    for q in ok:
        q.pop('no', None)
    print(f"[{slug}] parsed={len(questions)} ok={len(ok)} dropped={len(questions)-len(ok)} images_saved={img_count}")
    with open(os.path.join(OUT, f"questions_{slug}.json"), 'w', encoding='utf-8') as f:
        json.dump(ok, f, ensure_ascii=False, indent=1)
    return len(ok)


if __name__ == '__main__':
    os.makedirs(OUT, exist_ok=True)
    total = 0
    for fname, slug, label in FILES:
        total += parse_doc(os.path.join(SRC, fname), slug, label)
    print("TOTAL:", total)
