from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.exceptions import AppError
from app.models.agent import ChatConversation, ChatMessage
from app.models.mixins import utcnow
from app.models.system import User
from app.schemas.agent import (
    ChatMessageOut,
    ChatMessageRequest,
    ChatMessageResponse,
    ConversationDetail,
    ConversationOut,
)
from app.services.answer_service import ask_knowledge


router = APIRouter(prefix="/chat", tags=["智能问答"])


@router.get("/conversations", response_model=list[ConversationOut])
def get_conversations(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[ConversationOut]:
    rows = db.scalars(
        select(ChatConversation)
        .where(ChatConversation.user_id == user.id)
        .order_by(ChatConversation.updated_at.desc())
    ).all()
    return [ConversationOut.model_validate(row) for row in rows]


@router.post("/conversations", response_model=ConversationOut)
def create_conversation(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ConversationOut:
    row = ChatConversation(user_id=user.id, title="新对话")
    db.add(row)
    db.commit()
    db.refresh(row)
    return ConversationOut.model_validate(row)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(
    conversation_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ConversationDetail:
    row = db.scalar(
        select(ChatConversation)
        .options(selectinload(ChatConversation.messages))
        .where(
            ChatConversation.id == conversation_id,
            ChatConversation.user_id == user.id,
        )
    )
    if row is None:
        raise AppError("CONVERSATION_NOT_FOUND", "会话不存在", 404)
    return ConversationDetail.model_validate(row)


@router.delete("/conversations/{conversation_id}")
def delete_conversation(
    conversation_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, str]:
    row = db.scalar(
        select(ChatConversation).where(
            ChatConversation.id == conversation_id,
            ChatConversation.user_id == user.id,
        )
    )
    if row is None:
        raise AppError("CONVERSATION_NOT_FOUND", "会话不存在", 404)
    db.delete(row)
    db.commit()
    return {"message": "会话已删除"}


@router.post("/messages", response_model=ChatMessageResponse)
def post_message(
    payload: ChatMessageRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ChatMessageResponse:
    conversation = None
    if payload.conversation_id:
        conversation = db.scalar(
            select(ChatConversation).where(
                ChatConversation.id == payload.conversation_id,
                ChatConversation.user_id == user.id,
            )
        )
    if conversation is None:
        conversation = ChatConversation(
            user_id=user.id,
            title=payload.content[:36],
        )
        db.add(conversation)
        db.flush()
    user_message = ChatMessage(
        conversation_id=conversation.id,
        role="user",
        content=payload.content,
    )
    db.add(user_message)
    db.commit()
    response = ask_knowledge(db, payload.content, top_k=5, user=user)
    assistant_message = ChatMessage(
        conversation_id=conversation.id,
        role="assistant",
        content=response.answer,
        citations_json=[item.model_dump(mode="json") for item in response.citations],
    )
    db.add(assistant_message)
    conversation.updated_at = utcnow()
    db.commit()
    db.refresh(assistant_message)
    return ChatMessageResponse(
        conversation=ConversationOut.model_validate(conversation),
        message=ChatMessageOut.model_validate(assistant_message),
    )
