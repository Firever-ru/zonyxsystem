"""
Публикует стартовые версии политики конфиденциальности и пользовательского
соглашения из legal_content/*.md — удобно один раз прогнать при первом
деплое. Дальнейшие правки — через админку сайта (/admin/legal).

Использование:
    python -m scripts.publish_legal_docs
"""

import asyncio
from pathlib import Path

from sqlalchemy import select

from app.database import async_session_maker, init_db
from app.models import LegalDocument, LegalDocType

LEGAL_DIR = Path(__file__).resolve().parent.parent / "legal_content"


async def publish(db, doc_type: LegalDocType, content: str) -> None:
    result = await db.execute(select(LegalDocument.version))
    all_versions = result.scalars().all()
    new_version = (max(all_versions) if all_versions else 0) + 1

    prev_result = await db.execute(
        select(LegalDocument).where(LegalDocument.type == doc_type, LegalDocument.is_current.is_(True))
    )
    for doc in prev_result.scalars().all():
        doc.is_current = False

    db.add(LegalDocument(type=doc_type, version=new_version, content_markdown=content, is_current=True))


async def main() -> None:
    await init_db()

    privacy_text = (LEGAL_DIR / "privacy_policy.md").read_text(encoding="utf-8")
    terms_text = (LEGAL_DIR / "terms_of_service.md").read_text(encoding="utf-8")

    if "[впиши" in privacy_text or "[впиши" in terms_text:
        print(
            "⚠️  В текстах остались незаполненные плейсхолдеры вида [впиши сюда ...] "
            "— заполни их перед публикацией (данные оператора, дата вступления в силу)."
        )
        answer = input("Опубликовать как есть, с плейсхолдерами? (y/N): ")
        if answer.lower() != "y":
            print("Отменено.")
            return

    async with async_session_maker() as db:
        await publish(db, LegalDocType.PRIVACY_POLICY, privacy_text)
        await publish(db, LegalDocType.TERMS_OF_SERVICE, terms_text)
        await db.commit()

    print("Опубликовано: политика конфиденциальности и пользовательское соглашение.")


if __name__ == "__main__":
    asyncio.run(main())
