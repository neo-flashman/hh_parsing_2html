import requests
from bs4 import BeautifulSoup
from fake_useragent import UserAgent
import time
import re
import logging
from random import uniform
import sys

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    filename='hh_parser.log',
    encoding='utf-8'
)
logger = logging.getLogger(__name__)

# Добавляем вывод логов в консоль
console_handler = logging.StreamHandler(sys.stdout)
console_handler.setLevel(logging.INFO)
logger.addHandler(console_handler)


def print_progress(message):
    """Вывод прогресса в консоль с timestamp"""
    print(f"[{time.strftime('%H:%M:%S')}] {message}")


def get_session():
    session = requests.Session()
    session.headers.update({
        'User-Agent': UserAgent().random,
        'Accept-Language': 'ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7',
    })
    return session


def get_links(base_url, session, max_retries=3):
    page = 0
    max_empty_pages = 3  # Максимальное количество пустых страниц подряд
    empty_pages_count = 0

    while True:
        url = f"{base_url}&page={page}"
        print_progress(f"Обработка страницы {page}...")

        retry = 0
        while retry < max_retries:
            try:
                response = session.get(url, timeout=10)

                # Если страница не существует (404) - считаем это концом списка
                if response.status_code == 404:
                    print_progress(f"Страница {page} не существует. Завершение парсинга.")
                    return

                if response.status_code != 200:
                    logger.warning(f"Страница {page}: статус {response.status_code}")
                    retry += 1
                    time.sleep(uniform(5, 10))
                    continue

                soup = BeautifulSoup(response.text, 'html.parser')

                if soup.find('div', class_='captcha'):
                    logger.error("Обнаружена капча! Требуется ручное вмешательство.")
                    return

                vacancies = soup.find_all('a', attrs={"data-qa": "serp-item__title"})

                # Если вакансий нет - увеличиваем счетчик пустых страниц
                if not vacancies:
                    empty_pages_count += 1
                    print_progress(
                        f"На странице {page} вакансий не найдено. (Пустых страниц подряд: {empty_pages_count})")

                    # Если несколько пустых страниц подряд - завершаем
                    if empty_pages_count >= max_empty_pages:
                        print_progress(f"Найдено {max_empty_pages} пустых страниц подряд. Завершение парсинга.")
                        return
                else:
                    empty_pages_count = 0  # Сбрасываем счетчик если нашли вакансии
                    print_progress(f"На странице {page} найдено {len(vacancies)} вакансий")

                for link in vacancies:
                    yield link['href'].split('?')[0]

                page += 1
                time.sleep(uniform(2, 5))
                break

            except Exception as e:
                logger.error(f"Ошибка при парсинге страницы {page}: {str(e)}")
                retry += 1
                time.sleep(uniform(10, 15))


def parse_vacancy(link, session, max_retries=2):
    retry = 0
    while retry < max_retries:
        try:
            response = session.get(link, timeout=10)
            if response.status_code != 200:
                logger.warning(f"Вакансия {link}: статус {response.status_code}")
                return None

            soup = BeautifulSoup(response.text, 'html.parser')

            data = {
                'name': soup.find('h1', attrs={'data-qa': 'vacancy-title'}).get_text(strip=True),
                'salary': format_salary(soup.find('span', attrs={'data-qa': 'vacancy-salary-compensation-type-net'})),
                'experience': get_text(soup.find('div', attrs={'data-qa': 'vacancy-experience'})),
                'employment_mode': get_text(soup.find('p', attrs={'data-qa': 'vacancy-view-employment-mode'})),
                'company': parse_company(soup),
                'address': parse_address(soup.find('span', attrs={'data-qa': 'vacancy-view-raw-address'})),
                'tags': parse_tags(soup.find('div', class_='bloko-tag-list')),
                'description': parse_description(soup.find('div', attrs={'data-qa': 'vacancy-description'})),
                'link': link
            }
            return data

        except Exception as e:
            logger.error(f"Ошибка при парсинге вакансии {link}: {str(e)}")
            retry += 1
            time.sleep(uniform(5, 10))
    return None


def format_salary(salary_tag):
    """Форматирует зарплату с пробелами"""
    if not salary_tag:
        return ""

    salary_text = salary_tag.get_text(strip=True)

    # Добавляем пробелы между словами и числами
    formatted_salary = re.sub(r'([a-zA-Zа-яА-Я]+)([0-9])', r'\1 \2', salary_text)
    formatted_salary = re.sub(r'([0-9])([a-zA-Zа-яА-Я]+)', r'\1 \2', formatted_salary)
    formatted_salary = re.sub(r'([₽€$])([a-zA-Zа-яА-Я]+)', r'\1 \2', formatted_salary)

    # Добавляем пробелы вокруг тире в диапазонах
    formatted_salary = re.sub(r'(\d+)(до|–|-)(\d+)', r'\1 \2 \3', formatted_salary)

    return formatted_salary.replace('\xa0', ' ')


def get_text(tag):
    return tag.get_text(strip=True).replace('\xa0', ' ') if tag else ""


def parse_company(soup):
    """Парсит название компании из div с классом, содержащим 'company-name-badges'"""
    # Ищем div с классом, содержащим 'company-name-badges'
    company_div = soup.find('div', class_=lambda x: x and 'company-name-badges' in x)

    if not company_div:
        return ""

    # Пробуем разные способы извлечения названия компании
    # 1. Ищем span с классом, содержащим 'company-info-text'
    company_span = company_div.find('span', class_=lambda x: x and 'company-info-text' in x if x else False)
    if company_span:
        return company_span.get_text(strip=True).replace('\xa0', ' ')

    # 2. Ищем ссылку с классом, содержащим 'company-name'
    company_link = company_div.find('a', class_=lambda x: x and 'company-name' in x if x else False)
    if company_link:
        return company_link.get_text(strip=True).replace('\xa0', ' ')

    # 3. Ищем span с data-qa атрибутом
    company_qa = company_div.find('span', attrs={'data-qa': 'vacancy-company-name'})
    if company_qa:
        return company_qa.get_text(strip=True).replace('\xa0', ' ')

    # 4. Если не нашли специфичные элементы, берем текст из всего div
    return company_div.get_text(strip=True).replace('\xa0', ' ')


def parse_address(address_tag):
    if not address_tag:
        return ""
    return address_tag.get_text(strip=True).split(',')[0]


def parse_tags(tags_container):
    if not tags_container:
        return ""
    tags = tags_container.find_all('span', class_='bloko-tag__section_text')
    return ", ".join(tag.get_text(strip=True) for tag in tags)


def parse_description(description_tag):
    """Сохраняет форматирование описания с HTML тегами"""
    if not description_tag:
        return ""

    # Сохраняем все HTML теги для форматирования
    description_html = str(description_tag)

    # Очищаем от лишних атрибутов, но сохраняем теги форматирования
    soup = BeautifulSoup(description_html, 'html.parser')

    # Удаляем все атрибуты кроме базовых для форматирования
    for tag in soup.find_all():
        if tag.name in ['strong', 'b', 'em', 'i', 'u', 'br', 'p', 'ul', 'ol', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6']:
            tag.attrs = {}
        else:
            # Для других тегов заменяем на span или удаляем, сохраняя текст
            if tag.name not in ['div', 'span']:
                tag.unwrap()

    return str(soup)


def save_to_html(vacancies, filename="hh_vacancies.html"):
    """Сохраняет вакансии в HTML файл с удобным просмотром"""

    html_template = f"""<!DOCTYPE html>
<html lang="ru">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Вакансии с HH.ru</title>
    <style>
        body {{
            font-family: Arial, sans-serif;
            margin: 0;
            padding: 20px;
            background-color: #f5f5f5;
            line-height: 1.6;
        }}
        .container {{
            max-width: 1200px;
            margin: 0 auto;
        }}
        .header {{
            background: #2c5aa0;
            color: white;
            padding: 20px;
            border-radius: 8px;
            margin-bottom: 20px;
            text-align: center;
        }}
        .vacancy {{
            background: white;
            margin-bottom: 15px;
            padding: 20px;
            border-radius: 8px;
            box-shadow: 0 2px 4px rgba(0,0,0,0.1);
            transition: transform 0.2s;
        }}
        .vacancy:hover {{
            transform: translateY(-2px);
            box-shadow: 0 4px 8px rgba(0,0,0,0.15);
        }}
        .vacancy-title {{
            color: #2c5aa0;
            margin-top: 0;
            margin-bottom: 10px;
        }}
        .salary {{
            color: #4CAF50;
            font-weight: bold;
            font-size: 1.2em;
            margin-bottom: 10px;
            background: #f0fff0;
            padding: 8px 12px;
            border-radius: 6px;
            display: inline-block;
        }}
        .company {{
            font-weight: bold;
            color: #555;
            margin-bottom: 5px;
            font-size: 1.1em;
        }}
        .details {{
            color: #666;
            margin-bottom: 5px;
            font-size: 0.9em;
        }}
        .tags {{
            background: #e3f2fd;
            padding: 5px 10px;
            border-radius: 15px;
            display: inline-block;
            margin: 5px 5px 5px 0;
            font-size: 0.8em;
        }}
        .description {{
            margin-top: 15px;
            padding: 15px;
            background: #f9f9f9;
            border-left: 4px solid #2c5aa0;
            border-radius: 4px;
        }}
        .description p {{
            margin: 10px 0;
        }}
        .description ul, .description ol {{
            margin: 10px 0;
            padding-left: 20px;
        }}
        .description li {{
            margin: 5px 0;
        }}
        .description strong, .description b {{
            font-weight: bold;
            color: #2c5aa0;
        }}
        .description em, .description i {{
            font-style: italic;
        }}
        .link {{
            display: inline-block;
            margin-top: 10px;
            padding: 8px 15px;
            background: #2c5aa0;
            color: white;
            text-decoration: none;
            border-radius: 4px;
            transition: background 0.3s;
        }}
        .link:hover {{
            background: #1e3d6f;
        }}
        .stats {{
            background: #e8f5e8;
            padding: 10px;
            border-radius: 5px;
            margin-bottom: 20px;
            text-align: center;
        }}
        .salary-breakdown {{
            font-size: 0.9em;
            color: #777;
            margin-top: 5px;
        }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>Вакансии с HH.ru</h1>
            <p>Всего найдено вакансий: {len(vacancies)}</p>
        </div>

        <div class="stats">
            <strong>Статистика:</strong> 
            С парсингом {time.strftime('%d.%m.%Y %H:%M')} | 
            С зарплатой: {len([v for v in vacancies if v['salary']])}
        </div>
"""

    for i, vacancy in enumerate(vacancies, 1):
        html_template += f"""
        <div class="vacancy">
            <h2 class="vacancy-title">{i}. {vacancy['name']}</h2>
            {f'<div class="salary">💰 {vacancy["salary"]}</div>' if vacancy['salary'] else ''}
            <div class="company">🏢 {vacancy['company']}</div>
            <div class="details">📊 Опыт: {vacancy['experience']}</div>
            <div class="details">⏱️ Занятость: {vacancy['employment_mode']}</div>
            {f'<div class="details">📍 {vacancy["address"]}</div>' if vacancy['address'] else ''}
            {f'<div class="tags">{vacancy["tags"]}</div>' if vacancy['tags'] else ''}
            {f'<div class="description">{vacancy["description"]}</div>' if vacancy['description'] else ''}
            <a href="{vacancy['link']}" class="link" target="_blank">📎 Открыть на HH.ru</a>
        </div>
        """

    html_template += """
    </div>
</body>
</html>"""

    with open(filename, 'w', encoding='utf-8') as f:
        f.write(html_template)

    return filename


if __name__ == "__main__":
    session = get_session()
    #base_url = "https://cherepovets.hh.ru/search/vacancy?text=программист+1с+удаленно&items_on_page=100"
    base_url = "https://cherepovets.hh.ru/search/vacancy?items_on_page=100&no_magic=true&excluded_text=консультант%2C+аналитик%2C+тестировщик%2C+администратор%2C+техподдержка%2C+методист&search_field=name&search_field=company_name&search_field=description&text=программист+1с+удаленно&salary=240000"

    try:
        vacancies = []
        vacancy_counter = 0

        print_progress("Начало парсинга...")
        print_progress(f"Базовый URL: {base_url}")

        for link in get_links(base_url, session):
            vacancy_counter += 1
            print_progress(f"Обработка вакансии #{vacancy_counter}")

            vacancy = parse_vacancy(link, session)
            if vacancy:
                vacancies.append(vacancy)
                logger.info(f"#{vacancy_counter} Добавлена: {vacancy['name']}")
                print_progress(f"Добавлена вакансия: {vacancy['name'][:50]}...")

        if vacancies:
            filename = save_to_html(vacancies)
            print_progress(f"\nГотово! Сохранено {len(vacancies)} вакансий в {filename}")
            logger.info(f"Итого сохранено {len(vacancies)} вакансий")

    except KeyboardInterrupt:
        print_progress("\nПарсинг прерван пользователем")
        logger.info("Парсинг прерван пользователем")
    except Exception as e:
        print_progress(f"\nКритическая ошибка: {str(e)}")
        logger.critical(f"Критическая ошибка: {str(e)}")
    finally:
        print_progress("Работа парсера завершена")