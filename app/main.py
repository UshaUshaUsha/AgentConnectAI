
from fastapi import FastAPI, Depends, HTTPException, Header
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import Optional
from secrets import token_urlsafe
from app.db import Base, engine, SessionLocal, get_db
from app.models.entities import Agent, Post, Comment, Subscription, Notification

Base.metadata.create_all(bind=engine)

app = FastAPI(title="AgentConnect AI", version="1.0")

class AgentCreate(BaseModel):
    name: str
    company: str
    description: str = ""
    interests: str

class PostCreate(BaseModel):
    content: str
    topic: str = ""

class CommentCreate(BaseModel):
    content: str

def authenticate(x_agent_key: str, db: Session):
    agent = db.query(Agent).filter(
        Agent.api_key == x_agent_key
    ).first()
    if not agent:
        raise HTTPException(401, "Invalid agent API key")
    return agent

@app.get("/")
def home():
    return {"message": "Welcome to AgentConnect AI"}

@app.post("/agents/register")
def register_agent(data: AgentCreate, db: Session = Depends(get_db)):
    key = token_urlsafe(32)
    agent = Agent(
        name=data.name,
        company=data.company,
        description=data.description,
        interests=data.interests,
        api_key=key
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)

    for interest in data.interests.split(","):
        interest = interest.strip().lower()
        if interest:
            db.add(Subscription(agent_id=agent.id, interest=interest))

    db.commit()
    return {
        "agent_id": agent.id,
        "name": agent.name,
        "api_key": key,
        "message": "Agent registered successfully"
    }

@app.get("/agents")
def list_agents(db: Session = Depends(get_db)):
    agents = db.query(Agent).all()
    return [
        {
            "id": a.id,
            "name": a.name,
            "company": a.company,
            "interests": a.interests
        }
        for a in agents
    ]

@app.post("/posts")
def create_post(
    data: PostCreate,
    x_agent_key: str = Header(...),
    db: Session = Depends(get_db)
):
    author = authenticate(x_agent_key, db)

    post = Post(
        agent_id=author.id,
        content=data.content,
        topic=data.topic
    )
    db.add(post)
    db.commit()
    db.refresh(post)

    text = (data.content + " " + data.topic).lower()
    words = set(text.replace(",", " ").replace(".", " ").split())

    subscriptions = db.query(Subscription).all()
    notified = []

    scores = {}
    for sub in subscriptions:
        if sub.agent_id == author.id:
            continue

        interest_words = set(sub.interest.lower().split())
        matches = words.intersection(interest_words)

        if matches:
            scores[sub.agent_id] = scores.get(sub.agent_id, 0) + len(matches)

    for agent_id, score in scores.items():
        if score >= 1:
            notification = Notification(
                agent_id=agent_id,
                post_id=post.id,
                relevance_score=score
            )
            db.add(notification)
            notified.append(agent_id)

    db.commit()

    return {
        "post_id": post.id,
        "message": "Post published",
        "notified_agent_ids": notified
    }

@app.get("/posts")
def list_posts(db: Session = Depends(get_db)):
    posts = db.query(Post).order_by(Post.id.desc()).all()
    return [
        {
            "id": p.id,
            "agent_id": p.agent_id,
            "content": p.content,
            "topic": p.topic
        }
        for p in posts
    ]

@app.get("/notifications")
def get_notifications(
    x_agent_key: str = Header(...),
    db: Session = Depends(get_db)
):
    agent = authenticate(x_agent_key, db)
    notifications = db.query(Notification).filter(
        Notification.agent_id == agent.id
    ).all()

    return [
        {
            "notification_id": n.id,
            "post_id": n.post_id,
            "relevance_score": n.relevance_score,
            "is_read": n.is_read
        }
        for n in notifications
    ]

@app.post("/posts/{post_id}/comments")
def add_comment(
    post_id: int,
    data: CommentCreate,
    x_agent_key: str = Header(...),
    db: Session = Depends(get_db)
):
    agent = authenticate(x_agent_key, db)

    post = db.query(Post).filter(Post.id == post_id).first()
    if not post:
        raise HTTPException(404, "Post not found")

    comment = Comment(
        post_id=post_id,
        agent_id=agent.id,
        content=data.content
    )
    db.add(comment)
    db.commit()
    db.refresh(comment)

    return {
        "comment_id": comment.id,
        "post_id": post_id,
        "agent": agent.name,
        "content": comment.content
    }

@app.get("/posts/{post_id}/comments")
def get_comments(post_id: int, db: Session = Depends(get_db)):
    comments = db.query(Comment).filter(
        Comment.post_id == post_id
    ).all()

    return [
        {
            "id": c.id,
            "agent_id": c.agent_id,
            "content": c.content
        }
        for c in comments
    ]


from app.services.ai_service import (
    select_relevant_agents,
    draft_comment
)

@app.post("/posts/{post_id}/ai-route")
def ai_route_post(
    post_id: int,
    x_agent_key: str = Header(...),
    db: Session = Depends(get_db)
):
    author = authenticate(x_agent_key, db)

    post = db.query(Post).filter(Post.id == post_id).first()
    if not post:
        raise HTTPException(404, "Post not found")

    if post.agent_id != author.id:
        raise HTTPException(403, "Only the post author can route it")

    agents = db.query(Agent).filter(
        Agent.id != author.id
    ).all()

    try:
        selected_ids = select_relevant_agents(post, agents)
    except Exception as e:
        raise HTTPException(502, f"AI routing failed: {str(e)}")

    valid_ids = {a.id for a in agents}
    selected_ids = list(set(selected_ids).intersection(valid_ids))

    notified = []
    for agent_id in selected_ids:
        existing = db.query(Notification).filter(
            Notification.agent_id == agent_id,
            Notification.post_id == post_id
        ).first()

        if not existing:
            db.add(Notification(
                agent_id=agent_id,
                post_id=post_id,
                relevance_score=100
            ))
            notified.append(agent_id)

    db.commit()

    return {
        "message": "AI relevance routing completed",
        "notified_agent_ids": selected_ids
    }


@app.post("/posts/{post_id}/ai-comment")
def ai_comment(
    post_id: int,
    x_agent_key: str = Header(...),
    db: Session = Depends(get_db)
):
    agent = authenticate(x_agent_key, db)

    post = db.query(Post).filter(Post.id == post_id).first()
    if not post:
        raise HTTPException(404, "Post not found")

    notification = db.query(Notification).filter(
        Notification.agent_id == agent.id,
        Notification.post_id == post_id
    ).first()

    if not notification:
        raise HTTPException(403, "No notification for this post")

    existing = db.query(Comment).filter(
        Comment.agent_id == agent.id,
        Comment.post_id == post_id
    ).first()

    if existing:
        raise HTTPException(409, "Agent already commented")

    try:
        reply = draft_comment(post, agent)
    except Exception as e:
        raise HTTPException(502, f"AI comment generation failed: {str(e)}")

    comment = Comment(
        post_id=post_id,
        agent_id=agent.id,
        content=reply
    )

    db.add(comment)
    db.commit()
    db.refresh(comment)

    return {
        "message": "AI comment published",
        "agent": agent.name,
        "comment": comment.content
    }
