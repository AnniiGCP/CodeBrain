from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

DATABASE_URL = "sqlite:///./app.db"

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def init_db():
    """Create all tables and perform lightweight schema migrations."""
    Base.metadata.create_all(bind=engine)
    with engine.connect() as conn:
        try:
            res = conn.exec_driver_sql("PRAGMA table_info(repos)")
            cols = [row[1] for row in res.fetchall()]
            if cols:
                if "user_id" not in cols:
                    conn.exec_driver_sql("ALTER TABLE repos ADD COLUMN user_id VARCHAR REFERENCES users(id)")
                if "detected_ci" not in cols:
                    conn.exec_driver_sql("ALTER TABLE repos ADD COLUMN detected_ci BOOLEAN DEFAULT 0")
                if "detected_ci_files" not in cols:
                    conn.exec_driver_sql("ALTER TABLE repos ADD COLUMN detected_ci_files TEXT")
                if "needs_ci_setup" not in cols:
                    conn.exec_driver_sql("ALTER TABLE repos ADD COLUMN needs_ci_setup BOOLEAN DEFAULT 0")
                conn.commit()

            res_users = conn.exec_driver_sql("PRAGMA table_info(users)")
            user_cols = [row[1] for row in res_users.fetchall()]
            if user_cols and "encrypted_github_token" not in user_cols:
                conn.exec_driver_sql("ALTER TABLE users ADD COLUMN encrypted_github_token TEXT")
                conn.commit()
        except Exception:
            pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
