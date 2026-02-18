import os
import datetime
import time
import json
import io
import uuid
from flask import Flask, request, redirect, url_for, render_template_string, jsonify
from werkzeug.utils import secure_filename

# Google Drive OAuth Imports
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseUpload, MediaIoBaseDownload

app = Flask(__name__)

# ==========================================
# 1. CONFIGURATION (FROM VERCEL ENV VARS)
# ==========================================
# We read these from Vercel Settings, NOT from files
DRIVE_FOLDER_ID = os.environ.get('DRIVE_FOLDER_ID')
GOOGLE_TOKEN_JSON = os.environ.get('GOOGLE_TOKEN_JSON')
DB_FILENAME = 'task_database.json'

def get_drive_service():
    if not GOOGLE_TOKEN_JSON:
        print("❌ Error: GOOGLE_TOKEN_JSON env var missing.")
        return None
    try:
        token_info = json.loads(GOOGLE_TOKEN_JSON)
        creds = Credentials.from_authorized_user_info(token_info)
        return build('drive', 'v3', credentials=creds)
    except Exception as e:
        print(f"❌ Auth Error: {e}")
        return None

drive_service = get_drive_service()

# ==========================================
# 2. DRIVE HELPERS
# ==========================================
def get_db_file_id():
    if not drive_service: return None
    try:
        query = f"name = '{DB_FILENAME}' and '{DRIVE_FOLDER_ID}' in parents and trashed = false"
        results = drive_service.files().list(q=query, fields="files(id)").execute()
        files = results.get('files', [])
        return files[0]['id'] if files else None
    except: return None

def fetch_db():
    if not drive_service: return []
    try:
        file_id = get_db_file_id()
        if not file_id: return []
        request_obj = drive_service.files().get_media(fileId=file_id)
        fh = io.BytesIO()
        downloader = MediaIoBaseDownload(fh, request_obj)
        done = False
        while done is False: status, done = downloader.next_chunk()
        fh.seek(0)
        return json.load(fh)
    except: return []

def save_db(data):
    if not drive_service: return
    try:
        file_id = get_db_file_id()
        json_str = json.dumps(data, ensure_ascii=False, indent=2)
        fh = io.BytesIO(json_str.encode('utf-8'))
        media = MediaIoBaseUpload(fh, mimetype='application/json', resumable=True)
        if file_id:
            drive_service.files().update(fileId=file_id, media_body=media).execute()
        else:
            meta = {'name': DB_FILENAME, 'parents': [DRIVE_FOLDER_ID]}
            drive_service.files().create(body=meta, media_body=media).execute()
    except Exception as e: print(f"Save Error: {e}")

def upload_pdf_to_drive(file_obj, filename):
    if not drive_service or not file_obj: return None, None
    try:
        safe_name = secure_filename(filename)
        meta = {'name': f"{int(time.time())}_{safe_name}", 'parents': [DRIVE_FOLDER_ID]}
        media = MediaIoBaseUpload(io.BytesIO(file_obj.read()), mimetype='application/pdf', resumable=True)
        file = drive_service.files().create(body=meta, media_body=media, fields='id, webViewLink').execute()
        drive_service.permissions().create(fileId=file.get('id'), body={'role': 'reader', 'type': 'anyone'}).execute()
        return file.get('webViewLink'), safe_name
    except Exception as e: 
        print(f"Upload Error: {e}")
        return None, None

# ==========================================
# 3. FRONTEND & ROUTES
# ==========================================
HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="zh-TW">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>團隊工作區 (Drive)</title>
    <style>
        :root { --bg:#fff; --text:#000; --card:#fafafa; --border:#000; }
        [data-theme="dark"] { --bg:#121212; --text:#fff; --card:#1e1e1e; --border:#fff; }
        
        /* FONT FIX: Times New Roman for numbers/English, BiauKai/DFKai-SB for Chinese */
        body { 
            font-family: "Times New Roman", "BiauKai", "DFKai-SB", serif;
            background:var(--bg); 
            color:var(--text); 
            margin:0; 
            padding-bottom:80px; 
        }

        nav { padding:1rem; border-bottom:2px solid var(--border); display:flex; justify-content:space-between; }
        .container { max-width:800px; margin:2rem auto; padding:0 1rem; }
        .task-card { background:var(--card); border:2px solid var(--border); margin-bottom:2rem; padding:1.5rem; border-radius:8px; }
        input, textarea { width:100%; padding:10px; margin-bottom:10px; background:var(--bg); color:var(--text); border:1px solid var(--border); }
        
        button { 
            background:var(--bg); 
            color:var(--text); 
            border:1px solid var(--border); 
            padding:0.5rem 1rem; 
            cursor:pointer; 
            font-family: inherit; /* Inherit font fix */
        }
        
        .edit-only { display:none; }
        body.edit-mode .edit-only { display:block; }
        body.edit-mode .view-only { display:none; }

        /* NEWLINE FIX: Preserves line breaks in the description */
        .task-description {
            white-space: pre-wrap; 
            font-family: inherit;
        }
    </style>
</head>
<body>
    <nav>
        <b>📂 雲端工作區</b>
        <div>
            <button onclick="document.body.classList.toggle('edit-mode')">切換模式</button>
            <button onclick="localStorage.setItem('theme', document.body.getAttribute('data-theme')==='dark'?'light':'dark'); document.body.setAttribute('data-theme', localStorage.getItem('theme'))">主題</button>
        </div>
    </nav>

    <div class="container">
        <div class="edit-only" style="margin-bottom:2rem; border:2px dashed var(--border); padding:1rem;">
            <h3>➕ 新增任務</h3>
            <form action="/create" method="POST" enctype="multipart/form-data">
                <input type="text" name="title" placeholder="標題" required>
                <textarea name="description" placeholder="描述" required rows="5"></textarea>
                <input type="file" name="pdf" accept="application/pdf" required>
                <button type="submit">建立</button>
            </form>
        </div>

        {% for task in tasks %}
        <div class="task-card">
            
            <div class="view-only">
                <h3>{{ task.title }} <small>{{ task.last_updated }}</small></h3>
                
                <div class="task-description">{{ task.description }}</div>
                
                <br>
                {% if task.current_version_url %}
                <a href="{{ task.current_version_url }}" target="_blank"><button>📄 查看檔案</button></a>
                {% endif %}
                
                <div style="margin-top:10px; border-top:1px solid var(--border); padding-top:10px;">
                    {% for c in task.comments %}
                    <div><small>{{ c.date }}</small> {{ c.text }}</div>
                    {% endfor %}
                    <form action="/comment/{{ task.id }}" method="POST" style="margin-top:5px;">
                        <input type="text" name="comment" placeholder="留言..." required>
                        <button type="submit">送出</button>
                    </form>
                </div>
            </div>
            
            <div class="edit-only">
                <form action="/update/{{ task.id }}" method="POST" enctype="multipart/form-data">
                    <input type="text" name="title" value="{{ task.title }}">
                    <textarea name="description" rows="5">{{ task.description }}</textarea>
                    <input type="file" name="pdf">
                    <button type="submit">💾 儲存變更</button>
                </form>
                <div style="margin-top:10px;">
                    <form action="/delete/{{ task.id }}" method="POST" style="display:inline;"><button>🗑️ 刪除</button></form>
                </div>
            </div>
        </div>
        {% endfor %}
    </div>
    <script>
        if(localStorage.getItem('theme')==='dark') document.body.setAttribute('data-theme','dark');
    </script>
</body>
</html>
"""
@app.route('/')
def index():
    if not drive_service: return "❌ Vercel 設定錯誤: 請檢查環境變數 GOOGLE_TOKEN_JSON"
    tasks = fetch_db()
    return render_template_string(HTML_TEMPLATE, tasks=tasks)

@app.route('/create', methods=['POST'])
def create():
    f = request.files.get('pdf')
    url, name = upload_pdf_to_drive(f, f.filename)
    new_task = {
        'id': str(uuid.uuid4()),
        'title': request.form['title'],
        'description': request.form['description'],
        'last_updated': datetime.datetime.now().strftime('%Y-%m-%d'),
        'current_version_url': url,
        'comments': []
    }
    tasks = fetch_db()
    tasks.insert(0, new_task)
    save_db(tasks)
    return redirect('/')

@app.route('/update/<tid>', methods=['POST'])
def update(tid):
    tasks = fetch_db()
    for t in tasks:
        if t['id'] == tid:
            t['title'] = request.form['title']
            t['description'] = request.form['description']
            t['last_updated'] = datetime.datetime.now().strftime('%Y-%m-%d')
            f = request.files.get('pdf')
            if f and f.filename:
                url, _ = upload_pdf_to_drive(f, f.filename)
                t['current_version_url'] = url
    save_db(tasks)
    return redirect('/')

@app.route('/delete/<tid>', methods=['POST'])
def delete(tid):
    tasks = [t for t in fetch_db() if t['id'] != tid]
    save_db(tasks)
    return redirect('/')

@app.route('/comment/<tid>', methods=['POST'])
def comment(tid):
    tasks = fetch_db()
    for t in tasks:
        if t['id'] == tid:
            t['comments'].append({'text': request.form['comment'], 'date': datetime.datetime.now().strftime('%m/%d')})
    save_db(tasks)
    return redirect('/')

if __name__ == '__main__':
    app.run(debug=True)