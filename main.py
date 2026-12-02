import os
import json
import io
import base64
from fastapi import FastAPI, Depends, HTTPException, File, UploadFile
from fastapi.responses import StreamingResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.security import OAuth2PasswordRequestForm
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr
from dotenv import load_dotenv
from openai import OpenAI
from sqlalchemy.orm import Session
from pypdf import PdfReader
from pollinations import Pollinations

import models, auth
from database import engine

load_dotenv(override=True)
models.Base.metadata.create_all(bind=engine)

app = FastAPI()

# --- CORS FIX FOR DELETE ROUTES ---
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"), base_url="https://api.groq.com/openai/v1")
app.mount("/static", StaticFiles(directory="static"), name="static")

# --- CHANGE THIS TO YOUR LOGIN EMAIL TO ACCESS THE ADMIN DASHBOARD ---
ADMIN_EMAIL = "admin@mybot.com"

class UserCreate(BaseModel):
    email: EmailStr
    password: str

class ChatRequest(BaseModel):
    session_id: int
    messages: list

# --- AUTH ROUTES ---
@app.post("/register")
def register(user: UserCreate, db: Session = Depends(auth.get_db)):
    if db.query(models.User).filter(models.User.email == user.email).first():
        raise HTTPException(status_code=400, detail="Email already registered")
    new_user = models.User(email=user.email, hashed_password=auth.get_password_hash(user.password))
    db.add(new_user)
    db.commit()
    return {"message": "User created"}

@app.post("/token")
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(auth.get_db)):
    user = db.query(models.User).filter(models.User.email == form_data.username).first()
    if not user or not auth.verify_password(form_data.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    access_token = auth.create_access_token(data={"sub": user.email})
    return {"access_token": access_token, "token_type": "bearer"}

@app.get("/")
async def root():
    return FileResponse("static/index.html")

# --- FILE UPLOAD ROUTE ---
@app.post("/upload")
async def upload_file(file: UploadFile = File(...), current_user: models.User = Depends(auth.get_current_user)):
    content = await file.read()
    extracted_text = ""
    is_image = False
    base64_image = ""

    if file.content_type.startswith("image/"):
        is_image = True
        base64_image = base64.b64encode(content).decode('utf-8')
        extracted_text = "Image uploaded."
    elif file.filename.lower().endswith(".pdf"):
        try:
            pdf = PdfReader(io.BytesIO(content))
            for page in pdf.pages:
                extracted_text += page.extract_text() + "\n"
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Failed to read PDF: {str(e)}")
    else:
        try:
            extracted_text = content.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(status_code=400, detail="File must be a valid text or image.")

    return {"filename": file.filename, "text": extracted_text, "is_image": is_image, "base64": base64_image}

# --- SESSION ROUTES ---
@app.get("/sessions")
def get_sessions(current_user: models.User = Depends(auth.get_current_user), db: Session = Depends(auth.get_db)):
    sessions = db.query(models.ChatSession).filter(models.ChatSession.user_id == current_user.id).order_by(models.ChatSession.created_at.desc()).all()
    return [{"id": s.id, "title": s.title} for s in sessions]

@app.post("/sessions")
def create_session(current_user: models.User = Depends(auth.get_current_user), db: Session = Depends(auth.get_db)):
    new_session = models.ChatSession(user_id=current_user.id, title="New Chat")
    db.add(new_session)
    db.commit()
    return {"id": new_session.id, "title": new_session.title}

@app.get("/sessions/{session_id}")
def get_messages(session_id: int, current_user: models.User = Depends(auth.get_current_user), db: Session = Depends(auth.get_db)):
    session = db.query(models.ChatSession).filter(models.ChatSession.id == session_id, models.ChatSession.user_id == current_user.id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    msgs = db.query(models.ChatMessage).filter(models.ChatMessage.session_id == session_id).order_by(models.ChatMessage.timestamp).all()
    return [{"role": m.role, "content": m.content} for m in msgs]

@app.delete("/sessions/{session_id}")
def delete_session(session_id: int, current_user: models.User = Depends(auth.get_current_user), db: Session = Depends(auth.get_db)):
    session = db.query(models.ChatSession).filter(models.ChatSession.id == session_id, models.ChatSession.user_id == current_user.id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    db.delete(session)
    db.commit()
    return {"message": "Session deleted"}

# --- CHAT & IMAGE GENERATION ROUTE ---
@app.post("/chat")
async def chat_endpoint(request: ChatRequest, current_user: models.User = Depends(auth.get_current_user), db: Session = Depends(auth.get_db)):
    session = db.query(models.ChatSession).filter(models.ChatSession.id == request.session_id, models.ChatSession.user_id == current_user.id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    latest_msg = request.messages[-1]
    user_text = latest_msg["content"].lower()

    # --- 1. IMAGE EDITING (VISION AI) ---
    if "[USER_IMAGE]" in user_text:
        try:
            instruction = latest_msg["content"].split("[USER_IMAGE]")[0].strip()
            base64_img = latest_msg["content"].split("[USER_IMAGE]")[1].strip()

            # Ask Groq Vision to describe the image
            vision_response = client.chat.completions.create(
                model="llama-3.2-11b-vision-preview",
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": "Describe this image in extreme detail. Include colors, style, objects, lighting, and composition."},
                            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64_img}"}}
                        ]
                    }
                ]
            )
            image_description = vision_response.choices[0].message.content

            # Generate the edited image with Pollinations
            final_image_prompt = f"{image_description}. Modify it by following these instructions: {instruction}"
            poll_client = Pollinations()
            new_image_url = poll_client.generate_image(final_image_prompt, model="flux", width=1024, height=1024)
            
            display_content = f"I analyzed your image and edited it based on your request.\n\n![Edited Image]({new_image_url})"
            
            db.add(models.ChatMessage(session_id=request.session_id, role="user", content=instruction))
            db.add(models.ChatMessage(session_id=request.session_id, role="assistant", content=display_content))
            
            if len(request.messages) == 1:
                session.title = f"🖼️ Edited Image"
                db.add(session)
            db.commit()

            async def image_generator():
                yield f"data: {json.dumps({'token': display_content})}\n\n"
                yield "data: [DONE]\n\n"
            return StreamingResponse(image_generator(), media_type="text/event-stream")

        except Exception as e:
            async def error_generator():
                yield f"data: {json.dumps({'error': f'Image processing failed: {str(e)}'})}\n\n"
                yield "data: [DONE]\n\n"
            return StreamingResponse(error_generator(), media_type="text/event-stream")

    # --- 2. TEXT-TO-IMAGE (AUTO-DETECT) ---
    image_keywords = ["draw ", "generate an image", "create a picture", "make a photo", "paint "]
    wants_image = any(keyword in user_text for keyword in image_keywords)
    
    if wants_image and not user_text.startswith("/image "):
        prompt = latest_msg["content"]
        for phrase in ["draw a ", "draw ", "generate an image of ", "create a picture of ", "make a photo of "]:
            if prompt.lower().startswith(phrase):
                prompt = prompt[len(phrase):]
                break
        
        try:
            poll_client = Pollinations()
            image_url = poll_client.generate_image(prompt, model="flux", width=1024, height=1024)
            display_content = f"Here is your generated image for: *{prompt}*\n\n![{prompt}]({image_url})"
            
            db.add(models.ChatMessage(session_id=request.session_id, role="user", content=latest_msg["content"]))
            db.add(models.ChatMessage(session_id=request.session_id, role="assistant", content=display_content))
            
            if len(request.messages) == 1:
                session.title = f"🎨 {prompt[:25]}..."
                db.add(session)
            db.commit()

            async def image_generator():
                yield f"data: {json.dumps({'token': display_content})}\n\n"
                yield "data: [DONE]\n\n"
            return StreamingResponse(image_generator(), media_type="text/event-stream")
        except Exception:
            pass # If image fails, fall through to text AI

    # --- 3. MANUAL /image COMMAND ---
    if latest_msg["content"].startswith("/image "):
        prompt = latest_msg["content"].replace("/image ", "").strip()
        try:
            poll_client = Pollinations()
            image_url = poll_client.generate_image(prompt, model="flux", width=1024, height=1024)
            display_content = f"Here is your generated image for: *{prompt}*\n\n![{prompt}]({image_url})"
            
            db.add(models.ChatMessage(session_id=request.session_id, role="user", content=latest_msg["content"]))
            db.add(models.ChatMessage(session_id=request.session_id, role="assistant", content=display_content))
            if len(request.messages) == 1:
                session.title = f"🎨 {prompt[:25]}..."
                db.add(session)
            db.commit()
            
            async def image_generator():
                yield f"data: {json.dumps({'token': display_content})}\n\n"
                yield "data: [DONE]\n\n"
            return StreamingResponse(image_generator(), media_type="text/event-stream")
        except Exception as e:
            async def error_generator():
                yield f"data: {json.dumps({'error': f'Image generation failed: {str(e)}'})}\n\n"
                yield "data: [DONE]\n\n"
            return StreamingResponse(error_generator(), media_type="text/event-stream")

    # --- 4. NORMAL TEXT AI ---
    system_prompt = {
        "role": "system", 
        "content": "You are a helpful AI. If the user asks you to draw, generate, or create an image/picture, you must output exactly this format: [GENERATE_IMAGE: your prompt here]. Do not output anything else if they want an image."
    }
    
    api_messages = request.messages.copy()
    if not any(m["role"] == "system" for m in api_messages):
        api_messages.insert(0, system_prompt)

    if latest_msg["role"] == "user":
        new_msg = models.ChatMessage(session_id=request.session_id, role="user", content=latest_msg["content"])
        db.add(new_msg)
        if len(request.messages) == 1:
            session.title = latest_msg["content"][:30] + "..." if len(latest_msg["content"]) > 30 else latest_msg["content"]
            db.add(session)
        db.commit()

    async def stream_generator():
        full_response = ""
        is_image_request = False
        image_prompt = ""

        try:
            stream = client.chat.completions.create(
                model="openai/gpt-oss-120b", 
                messages=api_messages,
                stream=True,
            )
            for chunk in stream:
                if chunk.choices[0].delta.content is not None:
                    token = chunk.choices[0].delta.content
                    full_response += token
                    
                    if "[GENERATE_IMAGE:" in full_response:
                        is_image_request = True
                        continue
                    
                    if not is_image_request:
                        yield f"data: {json.dumps({'token': token})}\n\n"
                        
        except Exception as e:
            error_msg = str(e)
            if "429" in error_msg or "rate limit" in error_msg.lower():
                error_msg = "System is busy or the daily free limit has been reached."
            yield f"data: {json.dumps({'error': error_msg})}\n\n"
            
        finally:
            if is_image_request:
                try:
                    start = full_response.find("[GENERATE_IMAGE:") + len("[GENERATE_IMAGE:")
                    end = full_response.find("]", start)
                    image_prompt = full_response[start:end].strip()
                    
                    poll_client = Pollinations()
                    image_url = poll_client.generate_image(image_prompt, model="flux", width=1024, height=1024)
                    display_content = f"Here is your generated image for: *{image_prompt}*\n\n![{image_prompt}]({image_url})"
                    
                    db.add(models.ChatMessage(session_id=request.session_id, role="assistant", content=display_content))
                    db.commit()
                    
                    yield f"data: {json.dumps({'token': display_content})}\n\n"
                except Exception as e:
                    yield f"data: {json.dumps({'error': f'Image generation failed: {str(e)}'})}\n\n"
            
            elif full_response and not is_image_request:
                bot_msg = models.ChatMessage(session_id=request.session_id, role="assistant", content=full_response)
                db.add(bot_msg)
                db.commit()
                
            yield "data: [DONE]\n\n"

    return StreamingResponse(stream_generator(), media_type="text/event-stream")

# --- ADMIN DASHBOARD ROUTES ---
@app.get("/admin/users")
def get_all_users(current_user: models.User = Depends(auth.get_current_user), db: Session = Depends(auth.get_db)):
    if current_user.email != ADMIN_EMAIL:
        raise HTTPException(status_code=403, detail="Access Denied: You are not the admin.")
    users = db.query(models.User).all()
    result = []
    for u in users:
        session_count = db.query(models.ChatSession).filter(models.ChatSession.user_id == u.id).count()
        result.append({"id": u.id, "email": u.email, "total_chats": session_count})
    return result

@app.get("/admin/chats")
def get_all_chats(current_user: models.User = Depends(auth.get_current_user), db: Session = Depends(auth.get_db)):
    if current_user.email != ADMIN_EMAIL:
        raise HTTPException(status_code=403, detail="Access Denied: You are not the admin.")
    sessions = db.query(models.ChatSession).order_by(models.ChatSession.created_at.desc()).limit(50).all()
    result = []
    for s in sessions:
        result.append({
            "session_id": s.id,
            "user_email": s.owner.email,
            "title": s.title,
            "created_at": s.created_at.strftime("%Y-%m-%d %H:%M")
        })
    return result