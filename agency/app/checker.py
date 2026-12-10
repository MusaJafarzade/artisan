"""Проверка черновика отклика на непроверяемые утверждения. Детерминированно, без LLM."""
import re

from .services import match

RULES = [
    ("team_claim", "block", r"\b(our team|our specialists|our agency|our developers|we are a team|наша команда|наши специалисты|наше агентство|наши разработчики)\b",
     "Утверждение про команду/агентство: исполнитель один (с AI-инструментами)."),
    ("experience_claim", "block", r"\b(extensive experience|rich experience|years of experience|\d+\+?\s*years|proven track record|богатый опыт|большой опыт|\d+\+?\s*лет)\b",
     "Непроверяемый опыт: в фактах нет срока/объёма, который это подтверждает."),
    ("project_count", "block", r"\b\d+\+?\s*(projects|clients|проектов|клиентов)\b",
     "Количество проектов/клиентов не подтверждено фактами."),
    ("result_numbers", "block", r"\b\d+\s*%|\bроста?\b|\bincrease[d]? (sales|revenue|leads)\b",
     "Цифры результатов: у нас таких подтверждённых цифр нет."),
    ("guarantee", "block", r"\b(guarantee|guaranteed|гарантируем|гарантия)\b",
     "Гарантии результата запрещены."),
    ("we_voice", "warn", r"\b(we specialize|we specialise|мы специализируемся|специализируемся)\b",
     "«Мы специализируемся» без подтверждения в профиле: пиши конкретно, что делал и можешь показать."),
    ("we_plural", "warn", r"\b(our (experience|approach|clients|portfolio|services)|наш(а|е|и)? (опыт|подход|команда|портфолио|клиенты|услуги))\b",
     "«Наш/our» звучит как команда или агентство: исполнитель один. Пиши от первого лица («я», «сделаю»)."),
    ("scalable_claims", "warn", r"\b(scalable|enterprise|high-load|highload|масштабируем)\w*",
     "Заявка про масштабируемые/нагруженные системы: в фактах такого опыта нет."),
]


NEGATION = re.compile(r"(can'?t|cannot|can not|don'?t|do not|won'?t|no |not |never|without|не |нет |без )[^.!?\n]{0,40}$", re.I)


def _find(rx: str, text: str):
    """Первое совпадение, перед которым в пределах 40 символов нет отрицания («I can't claim 10 years»)."""
    for m in re.finditer(rx, text, re.I):
        if not NEGATION.search(text[max(0, m.start() - 45):m.start()]):
            return m
    return None


def check_draft(draft: str, job_text: str = "") -> dict:
    issues = []
    for code, level, rx, msg in RULES:
        m = _find(rx, draft)
        if m:
            issues.append({"code": code, "level": level, "found": m.group(0), "message": msg})
    services = match(job_text) if job_text else []
    if job_text and not services:
        issues.append({"code": "no_service_match", "level": "block", "found": "",
                       "message": "Ни одна услуга реестра не совпала с текстом проекта."})
    ok = not any(i["level"] == "block" for i in issues)
    return {"ok": ok, "issues": issues, "services": services}
