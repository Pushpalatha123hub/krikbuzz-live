"""Database engine + tables (SQLAlchemy). Works with SQLite or PostgreSQL."""
import os, datetime as dt
from sqlalchemy import (create_engine, Column, Integer, String, Boolean, DateTime, Text,
                        UniqueConstraint, Index)
from sqlalchemy.orm import declarative_base, sessionmaker

URL = os.getenv("DATABASE_URL", "sqlite:///./krikbuzz.db")
engine = create_engine(URL, connect_args={"check_same_thread": False} if URL.startswith("sqlite") else {},
                       pool_pre_ping=True)
Session = sessionmaker(engine, expire_on_commit=False)
Base = declarative_base()
now = lambda: dt.datetime.utcnow()


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    email = Column(String(255), unique=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    name = Column(String(80), nullable=False)
    role = Column(String(10), nullable=False, default="fan")  # fan | admin
    created_at = Column(DateTime, default=now)

    def public(self):
        return {"id": self.id, "email": self.email, "name": self.name, "role": self.role}


class Match(Base):
    __tablename__ = "matches"
    id = Column(String(40), primary_key=True)
    team_a = Column(String(60))
    team_b = Column(String(60))
    status = Column(String(20), default="live")


class Ball(Base):
    __tablename__ = "balls"
    id = Column(Integer, primary_key=True)
    match_id = Column(String(40), nullable=False)
    seq = Column(Integer, nullable=False)          # global, always increasing
    cycle = Column(Integer, nullable=False)        # demo match loops: each loop = new cycle
    innings = Column(Integer, nullable=False)
    over_no = Column(Integer, nullable=False)      # 1-based
    ball_in_over = Column(Integer, nullable=False)
    batter = Column(String(60)); bowler = Column(String(60))
    runs_bat = Column(Integer, default=0)
    extra_type = Column(String(10))                # wide | noball | None
    extra_runs = Column(Integer, default=0)
    is_legal = Column(Boolean, default=True)
    is_wicket = Column(Boolean, default=False)
    wicket_type = Column(String(20))
    commentary = Column(Text)
    created_at = Column(DateTime, default=now)
    __table_args__ = (UniqueConstraint("match_id", "seq"), Index("ix_ball_match_seq", "match_id", "seq"))

    def to_dict(self):
        return {"type": "ball", "match_id": self.match_id, "seq": self.seq, "cycle": self.cycle,
                "innings": self.innings, "over_no": self.over_no, "ball_in_over": self.ball_in_over,
                "batter": self.batter, "bowler": self.bowler, "runs_bat": self.runs_bat,
                "extra_type": self.extra_type, "extra_runs": self.extra_runs, "is_legal": self.is_legal,
                "is_wicket": self.is_wicket, "wicket_type": self.wicket_type,
                "commentary": self.commentary, "created_at": self.created_at.isoformat() + "Z"}


class Prediction(Base):
    __tablename__ = "predictions"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, nullable=False)
    match_id = Column(String(40), nullable=False)
    cycle = Column(Integer, nullable=False)
    innings = Column(Integer, nullable=False)
    over_no = Column(Integer, nullable=False)
    bucket = Column(String(6), nullable=False)
    points = Column(Integer, default=0)
    scored = Column(Boolean, default=False)
    created_at = Column(DateTime, default=now)
    # DB-level guarantee: one prediction per fan per over, even under races
    __table_args__ = (UniqueConstraint("user_id", "match_id", "cycle", "innings", "over_no"),)


class Chat(Base):
    __tablename__ = "chat_messages"
    id = Column(Integer, primary_key=True)
    match_id = Column(String(40), nullable=False)
    user_id = Column(Integer, nullable=False)
    user_name = Column(String(80))
    text = Column(Text, nullable=False)
    created_at = Column(DateTime, default=now)

    def to_dict(self):
        return {"type": "chat", "id": self.id, "user": self.user_name, "text": self.text,
                "created_at": self.created_at.isoformat() + "Z"}
