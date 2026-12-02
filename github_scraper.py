import asyncio
import json
import re
from bs4 import BeautifulSoup
from patchright.async_api import async_playwright

GROUP_ID = "63"
URL = f"https://schedule.uksivt.ru/public?id={GROUP_ID}&mode=group&semester=1"


def _room_from_text(text):
    match = re.search(r"(?:каб\.?|кабинет|ауд\.?)\s*([\w\-/]+)", text, re.I)
    if match:
        return match.group(1)
    if "·" in text:
        room = text.rsplit("·", 1)[1].strip()
        room = re.sub(r"^(?:каб\.?|кабинет|ауд\.?)\s*", "", room, flags=re.I).strip()
        return "" if room.lower() == "без кабинета" else room
    return ""


def _subject_without_teacher(text):
    text = re.sub(r"\s+", " ", text).strip()
    return re.split(r"\s+[—–-]\s+", text, maxsplit=1)[0].strip()


def _parse_cell(cell, default_time):
    subject_node = cell.select_one(".cell b")
    if not subject_node:
        return None

    subject = subject_node.get_text(" ", strip=True)
    meta = cell.select_one(".cell .meta")
    room = _room_from_text(meta.get_text(" ", strip=True)) if meta else ""
    replacement = cell.select_one(".cell .sub")
    replace = ""
    if replacement:
        now = replacement.select_one(".now")
        now_text = now.get_text(" ", strip=True) if now else ""
        replace = _subject_without_teacher(now_text) if now_text else ""
        replacement_room = _room_from_text(now_text)
        if replacement_room or re.search(r"без\s+кабинета", now_text, re.I):
            room = replacement_room
    return subject, room, replace, default_time


def parse_schedule(html):
    soup = BeautifulSoup(html, "html.parser")
    tables = soup.find_all("table")
    if not tables:
        raise RuntimeError("Таблица не найдена. Возможно, защита не пройдена.")
    rows = tables[0].find_all("tr")
    if not rows:
        raise RuntimeError("Строки расписания не найдены.")

    days_data = {}
    headers = []
    for th in rows[0].find_all(["th", "td"]):
        match = re.search(
            r"(Понедельник|Вторник|Среда|Четверг|Пятница|Суббота|Воскресенье),?\s*(\d{1,2}\.\d{1,2})",
            th.get_text(" ", strip=True), re.I,
        )
        day_name = f"{match.group(1)} {match.group(2)}" if match else None
        headers.append(day_name)
        if day_name:
            days_data[day_name] = []

    for tr in rows[1:]:
        cells = tr.find_all(["td", "th"])
        if len(cells) < 2:
            continue
        match = re.match(
            r"^(\d+)\s*(\d{2}:\d{2})(?:\s*(\d{2}:\d{2}))?",
            cells[0].get_text(" ", strip=True),
        )
        if not match:
            continue
        para, start, end = match.groups()
        default_time = f"{start}-{end}" if end else start

        for index, cell in enumerate(cells[1:], 1):
            if index >= len(headers) or not headers[index]:
                continue
            parsed = _parse_cell(cell, default_time)
            if not parsed:
                continue
            subject, room, replace, actual_time = parsed
            days_data[headers[index]].append({
                "para": para,
                "time": actual_time,
                "subject": subject,
                "room": room,
                "replace": replace,
            })

    return {"days": days_data, "group": "25ВЕБ-3"}


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch_persistent_context(
            user_data_dir=".browser_data",
            channel="chrome",
            headless=False,
            no_viewport=True,
            args=["--no-sandbox", "--disable-setuid-sandbox"],
        )
        page = await browser.new_page()
        print("Открываю страницу...")
        await page.goto(URL, wait_until="domcontentloaded", timeout=60000)
        print("Ждем прохождения проверки Cloudflare и появления таблицы (до 60 секунд)...")
        try:
            await page.wait_for_selector("table", timeout=60000)
            print("✅ Таблица успешно загружена!")
        except Exception as e:
            print(f"⚠️ Ошибка загрузки таблицы: {e}")
            with open("debug.html", "w", encoding="utf-8") as f:
                f.write(await page.content())
            await browser.close()
            raise

        html = await page.content()
        await browser.close()
        data = parse_schedule(html)
        with open("cache.json", "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print("Успешно сохранено в cache.json!")


if __name__ == "__main__":
    asyncio.run(main())
