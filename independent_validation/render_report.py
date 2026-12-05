"""Self-contained review board from measured development results; no network."""
from __future__ import annotations

import argparse
import html
import json
import re
from pathlib import Path

from .core import load_json


def render(summary, demos_text):
    sections = []
    for block in re.split(r"(?m)^## ", demos_text)[1:]:
        title, _, body = block.partition("\n")
        if re.match(r"D\d+\.", title):
            sections.append({"title": title, "text": body.strip().replace("**", "")})
    rows = []
    def pct(value): return "—" if value is None else f"{100*value:.1f}%"
    for row in summary["baselines"]:
        s = row["summary"]
        rows.append("<tr>" + "".join("<td>"+html.escape(str(v))+"</td>" for v in (
            row["method"], pct(s["candidate_recall_macro"]), pct(s["known_source_recall_macro"]),
            pct(s["numeric_accuracy_macro"]), f"{row['wall_seconds_median']:.5f}",
            "3/3 одинаковые ответы" if row["semantic_replay_identical"] else "различаются")) + "</tr>")
    data = json.dumps(sections, ensure_ascii=False).replace("<", "\\u003c")
    return """<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>PHARMA RADAR — независимая валидация</title><style>
:root{color-scheme:dark;--bg:#101714;--panel:#1a2520;--text:#edf3e9;--muted:#b4c3b8;--accent:#d9fa86;--blue:#a8c9f3;--border:#34483a}
*{box-sizing:border-box}body{margin:0 auto;max-width:1200px;padding:38px 24px;font:16px/1.6 system-ui,sans-serif;background:var(--bg);color:var(--text)}h1{font-size:clamp(30px,5vw,52px);line-height:1.08;letter-spacing:-.04em;margin:12px 0 25px}h2{font-size:26px;margin-top:38px}h3{font-size:19px;color:var(--accent)}p{max-width:90ch}.kicker{color:var(--accent);font-weight:700;letter-spacing:.13em;font-size:13px}.notice{border-left:4px solid var(--blue);padding:18px 22px;background:var(--panel)}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:16px}.stat{background:var(--panel);padding:20px;border:1px solid var(--border);border-radius:8px}.stat strong{display:block;color:var(--accent);font-size:34px}.muted{color:var(--muted)}table{width:100%;border-collapse:collapse;font-size:14px}th,td{text-align:left;padding:12px;border-bottom:1px solid var(--border)}th{color:var(--blue)}.scroll{overflow-x:auto}input{width:100%;padding:14px;background:var(--panel);color:var(--text);border:1px solid var(--border);border-radius:6px;font-size:16px}article{padding:10px 0 20px;border-bottom:1px solid var(--border)}article p{white-space:pre-wrap}details{margin-top:20px;padding:16px;background:var(--panel)}a{color:var(--blue)}code{overflow-wrap:anywhere}button{background:var(--accent);border:0;border-radius:4px;padding:8px 12px;color:#15200f;cursor:pointer}footer{margin-top:40px;color:var(--muted);font-size:13px}@media print{body{background:white;color:#162419}h3,.kicker,th{color:#24412c}.notice,.stat,details,input{background:white}.muted,footer{color:#354b3a}button,input{display:none}}
</style></head><body><div class="kicker">ИЗВАРИНО ФАРМА · INDEPENDENT VALIDATION</div><h1>Проверять исследование<br>от вопроса до решения</h1>
<p>Независимый протокол, исследовательские задания, эталоны, аудит источников и воспроизводимый оценщик. Изменения алгоритмов продукта и публикация на рабочем сайте не выполнялись.</p>
<div class="notice"><strong>Новое полное сравнение PHARMA RADAR / ChatGPT: не выполнено.</strong><br>Ниже — реальные локальные baselines небольшого sourcecard-пилота. Они не доказывают качество продукта, полноту интернета или преимущество над ChatGPT. Закрытый контроль не использовался.</div>
<section class="grid" aria-label="Состав пакета"><div class="stat"><strong>20</strong>исследовательских заданий</div><div class="stat"><strong>16 / 4</strong>разработка / контроль</div><div class="stat"><strong>8</strong>синтетических проверок оценщика</div><div class="stat"><strong>22</strong>демонстрационных сценария</div></section>
<h2>Что действительно выполнено</h2><p>Три повтора каждой простой политики на одинаковом замороженном разработочном корпусе. Числа отражают только известный reference pool. Научные и коммерческие выводы требуют независимой экспертной проверки.</p>
<div class="scroll"><table><thead><tr><th>Baseline</th><th>Recall кандидатов</th><th>Recall evidence lineage</th><th>Численные поля</th><th>Медиана wall, с</th><th>Повторяемость</th></tr></thead><tbody>""" + "".join(rows) + """</tbody></table></div>
<p class="muted">Baseline поиска не формирует клинические численные ответы: нулевое заполнение этих полей ожидаемо и не является измерением возможностей PHARMA RADAR. Время измерено на локальном вычислении и не сравнивается со временем веб-сеанса ChatGPT.</p>
<h2>Как устроена независимая проверка</h2><p>В режиме open-web участник получает вопрос, дату и бюджет без эталонных записей. Новые документы проходят одну общую ослеплённую проверку для обеих систем. Даты, идентичность, числа и единицы проверяются отдельно от клинической интерпретации. Источник, его зеркало и перевод не создают независимых доказательств.</p>
<p>Контроль отделён от разработочных материалов и зафиксирован хешами. Четыре контрольных случая относятся к разным семействам. Для действительно закрытого испытания необходим отдельный custodian: общий Unix-пользователь технически может читать соседние файлы. Исторический срез не устраняет знания поздних исходов в весах современной модели.</p>
<h2>Демонстрационные запросы</h2><label for="search">Поиск по теме или названию сценария</label><input id="search" type="search" placeholder="Например: клеточные продукты, Россия, цена, провал"><p id="count" class="muted"></p><section id="demos"></section>
<details><summary>Доказательства, которых ещё нет</summary><p>Независимая двойная клиническая разметка, закрытые результаты, полный исторический архив первоисточников, сопоставимые новые сеансы ChatGPT и PHARMA RADAR, валидированная коммерческая прогнозная модель. Неизвестные цены, права и возможности производства не заполнены произвольными числами.</p></details>
<footer>Все приведённые результаты доступны в JSON и журналах цикла. Эта страница — локальный материал приёмки, без внешних скриптов, аналитики и сетевых запросов.<br>Sourcecard benchmark: <code>""" + html.escape(summary["sourcecard_benchmark_sha256"]) + """</code></footer>
<script>const items="""+data+""";const list=document.querySelector('#demos'),q=document.querySelector('#search');function draw(){list.replaceChildren();let n=0;for(const x of items){if(!(x.title+' '+x.text).toLowerCase().includes(q.value.toLowerCase()))continue;n++;let a=document.createElement('article'),h=document.createElement('h3'),p=document.createElement('p');h.textContent=x.title;p.textContent=x.text;a.append(h,p);list.append(a)}document.querySelector('#count').textContent='Показано '+n+' из '+items.length}q.addEventListener('input',draw);draw();</script></body></html>"""


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__); p.add_argument("--summary", required=True); p.add_argument("--demos", required=True); p.add_argument("--out", required=True)
    a = p.parse_args()
    with Path(a.out).open("x", encoding="utf-8") as handle:
        handle.write(render(load_json(a.summary), Path(a.demos).read_text()))
