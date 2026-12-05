"""Browser acceptance on an isolated SQLite copy using the deployed application and a cached browser."""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import time
from urllib.request import urlopen
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
def run():
    url='http://127.0.0.1:18926'
    with tempfile.TemporaryDirectory(dir=ROOT) as folder:
        temp=Path(folder)
        for src,target in [(ROOT/'var/radar.sqlite3',temp/'radar.sqlite3'),(ROOT/'factory_state/releases.sqlite3',temp/'factory/releases.sqlite3')]:
            target.parent.mkdir(exist_ok=True)
            a=sqlite3.connect(src);b=sqlite3.connect(target);a.backup(b);b.close();a.close()
        # The QA clone never schedules production searches.
        with sqlite3.connect(temp/'radar.sqlite3') as c:c.execute("UPDATE watch SET enabled=0")
        env=dict(os.environ,RADAR_DATA=folder,RADAR_FACTORY=str(temp/'factory'),RADAR_PORT='18926')
        proc=subprocess.Popen([str(ROOT/'.venv/bin/python'),'-m','uvicorn','server:app','--host','127.0.0.1','--port','18926','--no-access-log','--log-level','warning'],cwd=ROOT,env=env)
        try:
            deadline=time.monotonic()+150
            while time.monotonic()<deadline:
                if proc.poll() is not None:raise RuntimeError(f'QA process exited: {proc.returncode}')
                try:
                    if urlopen(url,timeout=1).status==200:break
                except OSError:time.sleep(.4)
            else:raise RuntimeError('QA service did not start within 150 seconds')
            browser_path=next((Path.home()/'.cache/ms-playwright').glob('chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell'))
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=str(browser_path),headless=True)
                page=browser.new_page(viewport={'width':1360,'height':920})
                errors=[];page.on('pageerror',lambda e: errors.append(str(e)))
                page.set_default_timeout(40000);page.goto(url,wait_until="domcontentloaded")
                page.get_by_label('Локальный ключ').fill((temp/'operator.token').read_text().strip())
                page.get_by_role('button',name='Открыть',exact=True).click()
                page.get_by_role('heading',name='Радар возможностей').wait_for()
                page.get_by_role('button',name='Capivasertib',exact=True).click()
                page.get_by_role('button',name='Сценарий',exact=True).click()
                page.get_by_label('Месяц запуска').fill('7')
                page.get_by_role('button',name='Сохранить версию',exact=True).click()
                page.get_by_text('8\u00a0400\u00a0000',exact=True).first.wait_for()
                page.get_by_role('button',name='Чувствительность',exact=True).click()
                page.get_by_role('heading',name='Чувствительность годовой выручки').wait_for()
                page.get_by_role('button',name='Решение',exact=True).click()
                page.get_by_label('Основание и источник').fill('QA изолированная база')
                page.get_by_role('button',name='Сохранить версию').click()
                page.get_by_text('QA изолированная база',exact=False).first.wait_for()
                for tab in ['clinical','evidence','competition','market','review','overview']:
                    page.locator('[data-act="tab:'+tab+'"]').click()
                    page.locator('.tab.active[data-act="tab:'+tab+'"]').wait_for()
                page.locator('[data-act="nav:portfolio"]').click()
                page.get_by_role('button',name='Оптимизировать').click()
                page.get_by_text('Выбранные проекты: B, C.',exact=False).wait_for()
                page.get_by_role('button',name='Сохранить версию').click()
                page.get_by_role('heading',name='Сохранённые решения портфеля').wait_for()
                page.locator('[data-act="nav:factory"]').click()
                page.locator('summary').filter(has_text='Объём безубыточности').click()
                form=page.locator('form[data-module="break_even"]');form.get_by_role('button',name='Рассчитать').click()
                form.get_by_text('34 упаковок',exact=False).wait_for()
                page.get_by_text('Создать собственный калькулятор',exact=True).click()
                spec=json.loads((ROOT/'example_spec.json').read_text())
                spec['module']='browser_qa_margin'
                page.locator('#customspec textarea').fill(json.dumps(spec,ensure_ascii=False))
                page.get_by_role('button',name='Передать в фабрику').click()
                page.get_by_text('Спецификация передана в фабрику').wait_for()
                subprocess.run([str(ROOT/'.venv/bin/python'),'-c','import factory; factory.work()'],cwd=ROOT,env=env,check=True)
                page.reload();page.locator('summary').filter(has_text='Маржа одной упаковки').first.wait_for()
                for route,head in [('search','Поиск и мониторинг'),('methods','Реестр методов'),('clinical','Клиническая база'),('sources','Покрытие источников'),('activity','Журнал исследований'),('connect','Подключение к ChatGPT'),('radar','Радар возможностей')]:
                    page.locator('[data-act="nav:'+route+'"]').click();page.get_by_role('heading',name=head,exact=True).wait_for()
                page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(120)
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                assert not errors,errors
                print('Chromium desktop and mobile viewport: PASS. Auth, 9 dossier tabs, July scenario, sensitivity, decision, saved portfolio, factory calculator and navigation checked.')
                browser.close()
        finally:
            proc.terminate();proc.wait(timeout=10)
if __name__=='__main__':run()
