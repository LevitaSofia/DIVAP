import json
from datetime import datetime
from pathlib import Path

from sqlalchemy import (
    Boolean, Column, DateTime, Float, Integer, String, Text, create_engine
)
from sqlalchemy.orm import declarative_base, sessionmaker

DB_PATH = Path(__file__).parent.parent / "divap.db"
engine  = create_engine(f"sqlite:///{DB_PATH}", connect_args={"check_same_thread": False})
Base    = declarative_base()
Session = sessionmaker(bind=engine)


class SignalRecord(Base):
    __tablename__ = "signals"

    id         = Column(Integer, primary_key=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    symbol     = Column(String, index=True)
    timeframe  = Column(String)
    side       = Column(String)
    entrada    = Column(Float)
    stop       = Column(Float)
    alvo       = Column(Float)
    risco      = Column(Float)
    rr         = Column(Float)
    pilar_d    = Column(Boolean)
    pilar_v    = Column(Boolean)
    pilar_a    = Column(Boolean)
    pilar_p    = Column(Boolean)
    signal_ts  = Column(String)
    raw_json   = Column(Text)


def init_db():
    Base.metadata.create_all(engine)


def save_signal(sig: dict) -> int:
    session = Session()
    try:
        rec = SignalRecord(
            symbol    = sig["symbol"],
            timeframe = sig["timeframe"],
            side      = sig["side"],
            entrada   = sig["entrada"],
            stop      = sig["stop"],
            alvo      = sig["alvo"],
            risco     = sig["risco"],
            rr        = sig["rr"],
            pilar_d   = sig["pilares"]["D"],
            pilar_v   = sig["pilares"]["V"],
            pilar_a   = sig["pilares"]["A"],
            pilar_p   = sig["pilares"]["P"],
            signal_ts = sig["timestamp"],
            raw_json  = json.dumps(sig),
        )
        session.add(rec)
        session.commit()
        session.refresh(rec)
        return rec.id
    finally:
        session.close()


def get_recent_signals(limit: int = 50) -> list:
    session = Session()
    try:
        rows = (
            session.query(SignalRecord)
            .order_by(SignalRecord.created_at.desc())
            .limit(limit)
            .all()
        )
        result = []
        for r in rows:
            d = json.loads(r.raw_json)
            d["db_id"]      = r.id
            d["db_created"] = str(r.created_at)
            result.append(d)
        return result
    finally:
        session.close()


def count_signals() -> int:
    session = Session()
    try:
        return session.query(SignalRecord).count()
    finally:
        session.close()
