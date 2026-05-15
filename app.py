from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from datetime import datetime
import os
import markdown
import urllib.request
import json

# API Key and Model Config
API_KEY = "AIzaSyANgvUKGQU6e7c8nlBFvSN5CPGaZd7tVwg"
MODEL_NAME = "gemini-3-flash-preview"
SYSTEM_INSTRUCTION = "Siz O'zbekistonlik maktab o'quvchilariga biologiyadan yordam beruvchi BioMind AI tizimisiz. Eng asosiy qoida: Masalalarni yechishda faqat O'zbekiston maktab darsliklari va standartlariga asoslaning. Murakkab xalqaro biokimyo (NADH, FADH2) terminlaridan qoching. Masalan, energetik almashinuv masalalarida 2-bosqichda 2 ATF (200 kJ) va 3-bosqichda 36 ATF (2600 kJ, shundan 1160 kJ issiqlik) qoidasidan foydalanib, londa va tushunarli javob bering."

app = Flask(__name__)
app.config['SECRET_KEY'] = 'biomind-super-secret-key-123'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///database.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

# Oddiy DDoS va Brute-Force ga qarshi himoya
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=["200 per day", "50 per hour"],
    storage_uri="memory://"
)

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(150), unique=True, nullable=False)
    password = db.Column(db.String(150), nullable=False)
    chats = db.relationship('Chat', backref='user', lazy=True)

class Chat(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), nullable=False, default="Yangi tahlil")
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    is_pinned = db.Column(db.Boolean, default=False)
    messages = db.relationship('Message', backref='chat', lazy=True, cascade="all, delete-orphan")

class Message(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    chat_id = db.Column(db.Integer, db.ForeignKey('chat.id'), nullable=False)
    role = db.Column(db.String(50), nullable=False) # 'user' or 'ai'
    content = db.Column(db.Text, nullable=False)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

@app.route('/')
@login_required
def index():
    chats = Chat.query.filter_by(user_id=current_user.id).order_by(Chat.is_pinned.desc(), Chat.created_at.desc()).all()
    # Aktiv chat tanlanmagan holat
    return render_template('index.html', chats=chats, active_chat=None)

@app.route('/chat/<int:chat_id>')
@login_required
def view_chat(chat_id):
    chats = Chat.query.filter_by(user_id=current_user.id).order_by(Chat.is_pinned.desc(), Chat.created_at.desc()).all()
    chat = Chat.query.filter_by(id=chat_id, user_id=current_user.id).first_or_404()
    messages = Message.query.filter_by(chat_id=chat.id).order_by(Message.timestamp.asc()).all()
    return render_template('index.html', chats=chats, active_chat=chat, messages=messages)

@app.route('/login', methods=['GET', 'POST'])
@limiter.limit("5 per minute") # 1 daqiqada 5 martadan ortiq login qilish mumkin emas
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
        
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        
        user = User.query.filter_by(username=username).first()
        
        if user and check_password_hash(user.password, password):
            login_user(user, remember=True)
            return redirect(url_for('index'))
        else:
            flash('Login yoki parol noto\'g\'ri!', 'error')
            
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        
        user = User.query.filter_by(username=username).first()
        if user:
            flash('Bu foydalanuvchi nomi band.', 'error')
            return redirect(url_for('register'))
            
        new_user = User(username=username, password=generate_password_hash(password, method='scrypt'))
        db.session.add(new_user)
        db.session.commit()
        
        flash('Muvaffaqiyatli ro\'yxatdan o\'tdingiz! Endi tizimga kiring.', 'success')
        return redirect(url_for('login'))
    return render_template('register.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))

@app.route('/api/chat', methods=['POST'])
@login_required
def new_chat():
    data = request.json
    title = data.get('title', 'Yangi tahlil')
    chat = Chat(title=title, user_id=current_user.id)
    db.session.add(chat)
    db.session.commit()
    return jsonify({"success": True, "chat_id": chat.id})

@app.route('/api/chat/<int:chat_id>', methods=['DELETE'])
@login_required
def delete_chat(chat_id):
    chat = Chat.query.filter_by(id=chat_id, user_id=current_user.id).first_or_404()
    db.session.delete(chat)
    db.session.commit()
    return jsonify({"success": True})

@app.route('/api/chat/<int:chat_id>/pin', methods=['POST'])
@login_required
def pin_chat(chat_id):
    chat = Chat.query.filter_by(id=chat_id, user_id=current_user.id).first_or_404()
    chat.is_pinned = not chat.is_pinned
    db.session.commit()
    return jsonify({"success": True, "is_pinned": chat.is_pinned})

@app.route('/api/message', methods=['POST'])
@login_required
def send_message():
    data = request.json
    content = data.get('content')
    chat_id = data.get('chat_id')
    image_b64 = data.get('image')
    mime_type = data.get('mimeType')
    
    if not content and not image_b64:
        return jsonify({"success": False, "error": "Xabar yoki rasm kiritilmadi"}), 400
        
    if not chat_id:
        # Yangi chat yaratish
        title = (content[:30] + "...") if content else "Yangi rasm"
        chat = Chat(user_id=current_user.id, title=title)
        db.session.add(chat)
        db.session.commit()
        chat_id = chat.id
    else:
        chat = Chat.query.get(chat_id)
        if not chat:
            return jsonify({"success": False, "error": "Chat topilmadi"}), 404
            
    # Foydalanuvchi xabarini saqlash
    display_content = f"📷 [Rasm yuborildi] {content}" if image_b64 else content
    user_msg = Message(chat_id=chat_id, role='user', content=display_content)
    db.session.add(user_msg)
    db.session.commit()
    
    # Geminidan javob olish
    try:
        history = Message.query.filter_by(chat_id=chat_id).order_by(Message.timestamp.asc()).all()
        contents = []
        
        for h in history[:-1]:
            role = 'user' if h.role == 'user' else 'model'
            contents.append({"role": role, "parts": [{"text": h.content}]})
            
        current_parts = []
        if content:
            current_parts.append({"text": content})
        if image_b64 and mime_type:
            current_parts.append({
                "inlineData": {
                    "mimeType": mime_type,
                    "data": image_b64
                }
            })
        if not current_parts and image_b64:
            current_parts.append({"text": "Bu rasmda nima bor?"})
            
        contents.append({"role": "user", "parts": current_parts})
        
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL_NAME}:generateContent?key={API_KEY}"
        
        if not history:
             contents.insert(0, {"role": "user", "parts": [{"text": SYSTEM_INSTRUCTION}]})
             contents.insert(1, {"role": "model", "parts": [{"text": "Tushunarli, men mutaxassisman va darslikka asoslanib javob beraman."}]})
             
        payload = {
            "contents": contents,
            "generationConfig": {
                "temperature": 0.7,
                "maxOutputTokens": 8192
            }
        }
        
        req = urllib.request.Request(
            url, 
            data=json.dumps(payload).encode('utf-8'), 
            headers={'Content-Type': 'application/json'}
        )
        
        with urllib.request.urlopen(req) as response:
            result = json.loads(response.read().decode('utf-8'))
            ai_content = result['candidates'][0]['content']['parts'][0]['text']
        
        html_content = markdown.markdown(ai_content)
        
        ai_msg = Message(chat_id=chat_id, role='ai', content=ai_content)
        db.session.add(ai_msg)
        db.session.commit()
        
        return jsonify({
            "success": True, 
            "chat_id": chat_id, 
            "response": html_content,
            "raw_response": ai_content
        })
    except urllib.error.HTTPError as e:
        error_msg = e.read().decode('utf-8')
        print("API HTTP Xatosi: ", error_msg)
        return jsonify({"success": False, "error": f"API Xatosi: {error_msg}"}), 500
    except Exception as e:
        import traceback
        traceback.print_exc()
        print("Xatolik: ", e)
        return jsonify({"success": False, "error": f"AI Xatosi: {str(e)}"}), 500

# Initialize database
with app.app_context():
    db.create_all()
    if not User.query.filter_by(username='admin').first():
        default_user = User(username='admin', password=generate_password_hash('admin123', method='scrypt'))
        db.session.add(default_user)
        db.session.commit()

if __name__ == '__main__':
    app.run(debug=True, port=5500)
