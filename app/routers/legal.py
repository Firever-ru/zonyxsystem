from sqlalchemy import select
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import LegalDocument, User
from app.schemas import LegalDocumentCreate, LegalDocumentOut

router = APIRouter(prefix="/legal", tags=["legal"])


async def _require_admin(user_id: str, db: AsyncSession) -> User:
    user = await db.get(User, user_id)
    if user is None or not user.is_admin:
        raise HTTPException(403, "Требуются права администратора")
    return user


@router.get("/current", response_model=list[LegalDocumentOut])
async def get_current_documents(db: AsyncSession = Depends(get_db)):
    """Бот и сайт вызывают это, чтобы показать актуальные тексты документов."""
    result = await db.execute(select(LegalDocument).where(LegalDocument.is_current.is_(True)))
    return result.scalars().all()


@router.post("", response_model=LegalDocumentOut)
async def publish_new_version(payload: LegalDocumentCreate, db: AsyncSession = Depends(get_db)):
    """
    Публикует новую версию документа (для админки). Помечает предыдущую версию
    этого типа как неактуальную — версия растёт глобально по максимуму среди
    ОБОИХ типов документов, чтобы принятие было "принял оба сразу".
    """
    await _require_admin(payload.admin_user_id, db)

    result = await db.execute(select(LegalDocument.version))
    all_versions = result.scalars().all()
    new_version = (max(all_versions) if all_versions else 0) + 1

    # Снимаем флаг is_current с текущей версии этого же типа документа
    prev_result = await db.execute(
        select(LegalDocument).where(LegalDocument.type == payload.type, LegalDocument.is_current.is_(True))
    )
    for doc in prev_result.scalars().all():
        doc.is_current = False

    new_doc = LegalDocument(
        type=payload.type,
        version=new_version,
        content_markdown=payload.content_markdown,
        is_current=True,
    )
    db.add(new_doc)
    await db.commit()
    await db.refresh(new_doc)
    return new_doc
