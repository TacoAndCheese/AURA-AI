from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.ext.declarative import declarative_base

# --- LOCAL DEVELOPMENT ---
# This is the path for your local computer (where it creates a file next to your main.py)
SQLALCHEMY_DATABASE_URL = "sqlite:///./chatbot.db"

# --- FOR RENDER DEPLOYMENT ---
# If you attach a Persistent Disk on Render, uncomment the line below and comment out the local one.
# (Assuming you mount the disk at /data)
# SQLALCHEMY_DATABASE_URL = "sqlite:////data/chatbot.db"

# Create the engine. 
# check_same_thread=False is required for SQLite to work with FastAPI (multi-threaded).
engine = create_engine(
    SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False}
)

# Create a session maker to handle database queries
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Base class for our database models
Base = declarative_base()