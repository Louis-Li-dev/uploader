import os
import datetime
import time
import json
import io
import uuid
from flask import Flask, request, redirect, url_for, render_template_string, jsonify
from werkzeug.utils import secure_filename

# Google Drive OAuth Imports
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseUpload, MediaIoBaseDownload

# ==========================================
# 1. CONFIGURATION & SETUP
# ==========================================
app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CREDENTIALS_FILE = os.path.join(BASE_DIR, 'credentials.json')
TOKEN_FILE = os.path.join(BASE_DIR, 'token.json')
FOLDER_ID_FILE = os.path.join(BASE_DIR, 'folder_id.txt')
DB_FILENAME = 'task_database.json'
SCOPES = ['https://www.googleapis.com/auth/drive']

# Clean and Read Folder ID
try:
    with open(FOLDER_ID_FILE, 'r') as f:
        raw_id = f.read().strip()
        DRIVE_FOLDER_ID = raw_id.split('?')[0].split('&')[0]
except FileNotFoundError:
    print("❌ Error: folder_id.txt not found. Please create it.")
    DRIVE_FOLDER_ID = None

# Initialize Drive with User Login (OAuth)
def get_drive_service():
    creds = None
    # 1. Load existing token if available
    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
    
    # 2. If no valid token, let user log in via browser
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except:
                os.remove(TOKEN_FILE)
                return get_drive_service() # Retry
        else:
            if not os.path.exists(CREDENTIALS_FILE):
                print("❌ Error: credentials.json missing. Download OAuth Client ID from Google Cloud.")
                return None
            
            print("🌍 Opening browser for login...")
            flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
            creds = flow.run_local_server(port=0)
        
        # 3. Save the token for next time
        with open(TOKEN_FILE, 'w') as token:
            token.write(creds.to_json())

    return build('drive', 'v3', credentials=creds)

# Global Service Instance
try:
    drive_service = get_drive_service()
    print("✅ Successfully connected to Google Drive as User.")
except Exception as e:
    print(f"❌ Connection Failed: {e}")
    drive_service = None

# ==========================================
# 2. DRIVE HELPERS
# ==========================================

def get_db_file_id():
    try:
        query = f"name = '{DB_FILENAME}' and '{DRIVE_FOLDER_ID}' in parents and trashed = false"
        results = drive_service.files().list(q=query, fields="files(id)").execute()
        files = results.get('files', [])
        return files[0]['id'] if files else None
    except Exception as e:
        print(f"DB Find Error: {e}")
        return None

def fetch_db():
    try:
        file_id = get_db_file_id()
        if not file_id: return []
        request = drive_service.files().get_media(fileId=file_id)
        fh = io.BytesIO()
        downloader = MediaIoBaseDownload(fh, request)
        done = False
        while done is False:
            status, done = downloader.next_chunk()
        fh.seek(0)
        return json.load(fh)
    except Exception as e:
        # If file is empty or new, return empty list
        return []

def save_db(data):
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
    except Exception as e:
        print(f"Save DB Error: {e}")

def upload_pdf_to_drive(file_obj, filename):
    if not file_obj or not filename: return None, None
    try:
        safe_name = secure_filename(filename)
        # Upload using the USER'S quota
        meta = {'name': f"{int(time.time())}_{safe_name}", 'parents': [DRIVE_FOLDER_ID]}
        media = MediaIoBaseUpload(io.BytesIO(file_obj.read()), mimetype='application/pdf', resumable=True)
        
        file = drive_service.files().create(body=meta, media_body=media, fields='id, webViewLink').execute()
        
        # Ensure it is viewable by anyone with the link
        drive_service.permissions().create(fileId=file.get('id'), body={'role': 'reader', 'type': 'anyone'}).execute()
        
        return file.get('webViewLink'), safe_name
    except Exception as e:
        print(f"Upload Error: {e}")
        return None, None

# ==========================================
# 3. FRONTEND (Identical to before)
# ==========================================
HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="zh-TW">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>團隊工作區 (Drive)</title>
    <style>
        :root { --bg:#fff; --text:#000; --card:#fafafa; --border:#000; --toast-bg:#000; --toast-text:#fff; }
        [data-theme="dark"] { --bg:#121212; --text:#fff; --card:#1e1e1e; --border:#fff; --toast-bg:#fff; --toast-text:#000; }
        * { box-sizing:border-box; transition:0.2s; }
        body { font-family:sans-serif; background:var(--bg); color:var(--text); margin:0; padding-bottom:80px; }
        nav { position:sticky; top:0; background:var(--bg); border-bottom:2px solid var(--border); padding:1rem; display:flex; justify-content:space-between; align-items:center; z-index:100; }
        button { background:var(--bg); color:var(--text); border:1px solid var(--border); padding:0.6rem 1rem; cursor:pointer; font-weight:bold; border-radius:4px; }
        .container { max-width:800px; margin:2rem auto; padding:0 1rem; }
        .task-card { background:var(--card); border:2px solid var(--border); margin-bottom:2rem; padding:1.5rem; border-radius:8px; box-shadow:4px 4px 0 var(--border); }
        input[type="text"], textarea { width:100%; padding:12px; margin-bottom:15px; background:var(--bg); color:var(--text); border:1px solid var(--border); border-radius:4px; }
        
        /* Fixed File Button */
        .custom-file-btn { 
            display:block; padding:1rem; border:2px dashed var(--border); 
            text-align:center; cursor:pointer; background:var(--card); 
            margin-bottom:10px; font-weight:bold; 
        }
        .custom-file-btn:hover { background:rgba(128,128,128,0.1); }
        .visually-hidden { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0, 0, 0, 0); border: 0; }

        body:not(.edit-mode) .edit-only { display:none!important; }
        body.edit-mode .view-only { display:none!important; }
        body.edit-mode .task-card { border-style:dashed; }

        #progress-overlay { display:none; position:fixed; top:0; left:0; width:100%; height:100%; background:rgba(0,0,0,0.7); z-index:999; justify-content:center; align-items:center; flex-direction:column; color:white; font-weight:bold; }
        progress { width:80%; max-width:400px; height:20px; }
        #toast { visibility:hidden; position:fixed; left:50%; top:30px; transform:translateX(-50%); background:var(--toast-bg); color:var(--toast-text); padding:16px 24px; border-radius:50px; font-weight:bold; z-index:1000; opacity:0; }
        #toast.show { visibility:visible; opacity:1; top:50px; }
    </style>
</head>
<body>
    <div id="toast">✅ 完成！</div>
    <div id="progress-overlay">
        <div style="margin-bottom:10px;">處理中...</div>
        <progress id="upload-progress" value="0" max="100"></progress>
    </div>

    <nav>
        <div style="font-weight:900; font-size:1.2rem;">📂 雲端工作區</div>
        <div style="display:flex; gap:10px;">
            <button onclick="toggleTheme()">切換主題</button>
            <button onclick="toggleEditMode()">編輯模式</button>
        </div>
    </nav>

    <div class="container">
        <div class="edit-only" style="margin-bottom:3rem; padding:20px; border:2px dashed var(--border); border-radius:8px;">
            <h3>➕ 新增任務</h3>
            <form class="ajax-form" action="/create" method="POST" enctype="multipart/form-data" data-type="create">
                <input type="text" name="title" placeholder="標題 (必填)" required>
                <textarea name="description" placeholder="描述" rows="3" required></textarea>
                
                <label for="create-file-input" class="custom-file-btn" id="create-file-label">
                    📂 點擊選擇 PDF (必填)
                </label>
                <input type="file" name="pdf" accept="application/pdf" id="create-file-input" class="visually-hidden" 
                       onchange="document.getElementById('create-file-label').innerText='✅ 已選擇: '+this.files[0].name">
                
                <button type="submit" style="width:100%; margin-top:10px;">建立任務</button>
            </form>
        </div>

        {% for task in tasks %}
        <div class="task-card">
            <div class="view-only">
                <div style="display:flex; justify-content:space-between; margin-bottom:1rem; border-bottom:1px solid var(--border); padding-bottom:1rem;">
                    <div><h2 style="margin:0;">{{ task.title }}</h2><small>更新: {{ task.last_updated }}</small></div>
                    {% if task.current_version_url %}
                    <a href="{{ task.current_version_url }}" target="_blank"><button>📄 查看 PDF</button></a>
                    {% else %}<button disabled>無檔案</button>{% endif %}
                </div>
                <p style="white-space:pre-wrap;">{{ task.description }}</p>
                <details>
                    <summary style="cursor:pointer; font-weight:bold; margin:1rem 0;">📜 歷史版本</summary>
                    <ul>
                    {% for v in task.versions %}
                        <li><a href="{{ v.file_url }}" target="_blank" style="color:var(--text);">{{ v.filename }}</a> <small>({{ v.date }})</small></li>
                    {% endfor %}
                    </ul>
                </details>
                <div style="margin-top:1rem; border-top:1px solid var(--border); padding-top:1rem;">
                    <strong>💬 留言</strong>
                    <div style="margin:10px 0; padding-left:10px; border-left:2px solid var(--border);">
                        {% for c in task.comments %}
                        <div style="margin-bottom:5px;"><small>[{{ c.date }}]</small> {{ c.text }}</div>
                        {% endfor %}
                    </div>
                    <form class="ajax-form" action="/comment/{{ task.id }}" method="POST" style="display:flex; gap:10px;">
                        <input type="text" name="comment" placeholder="留言..." required style="margin:0;">
                        <button type="submit">送出</button>
                    </form>
                </div>
            </div>

            <div class="edit-only">
                <div style="display:flex; justify-content:space-between; margin-bottom:15px;">
                    <div>
                        <form action="/move/{{ task.id }}/up" method="POST" style="display:inline;"><button>▲</button></form>
                        <form action="/move/{{ task.id }}/down" method="POST" style="display:inline;"><button>▼</button></form>
                    </div>
                    <form action="/delete/{{ task.id }}" method="POST" onsubmit="return confirm('刪除？');"><button style="color:red; border-color:red;">🗑️</button></form>
                </div>
                <form class="ajax-form" action="/update/{{ task.id }}" method="POST" enctype="multipart/form-data">
                    <input type="text" name="title" value="{{ task.title }}" required>
                    <textarea name="description" rows="5" required>{{ task.description }}</textarea>
                    
                    <label for="file-{{ task.id }}" class="custom-file-btn" id="label-{{ task.id }}">📂 更新 PDF (選填)</label>
                    <input type="file" name="pdf" accept="application/pdf" id="file-{{ task.id }}" class="visually-hidden"
                           onchange="document.getElementById('label-{{ task.id }}').innerText='✅ 已選擇: '+this.files[0].name">

                    <button type="submit" style="width:100%; margin-top:15px;">💾 儲存</button>
                </form>
            </div>
        </div>
        {% endfor %}
    </div>

    <script>
        const body = document.body;
        if(localStorage.getItem('theme')==='dark') body.setAttribute('data-theme','dark');
        if(localStorage.getItem('editMode')==='true') body.classList.add('edit-mode');
        function toggleTheme() {
            const next = body.getAttribute('data-theme')==='dark'?'light':'dark';
            body.setAttribute('data-theme', next);
            localStorage.setItem('theme', next);
        }
        function toggleEditMode() {
            body.classList.toggle('edit-mode');
            localStorage.setItem('editMode', body.classList.contains('edit-mode'));
        }

        document.querySelectorAll('.ajax-form').forEach(f => {
            f.addEventListener('submit', e => {
                e.preventDefault();
                if(f.dataset.type === 'create') {
                    const fileInput = document.getElementById('create-file-input');
                    if(!fileInput.files.length) { alert("⚠️ 請選擇一個 PDF 檔案！"); return; }
                }
                const overlay = document.getElementById('progress-overlay');
                const bar = document.getElementById('upload-progress');
                overlay.style.display = 'flex';
                bar.value = 10; 
                const xhr = new XMLHttpRequest();
                xhr.open(f.method, f.action);
                xhr.setRequestHeader('X-Requested-With', 'XMLHttpRequest');
                xhr.upload.onprogress = ev => { if (ev.lengthComputable) bar.value = (ev.loaded / ev.total) * 100; };
                xhr.onload = () => {
                    if (xhr.status === 200) {
                        document.getElementById('toast').className = "show";
                        setTimeout(() => window.location.reload(), 1500);
                    } else {
                        alert("Error: " + xhr.responseText);
                        overlay.style.display = 'none';
                    }
                };
                xhr.send(new FormData(f));
            });
        });
    </script>
</body>
</html>
"""

# ==========================================
# 4. BACKEND ROUTES
# ==========================================
def is_ajax(): return request.headers.get('X-Requested-With') == 'XMLHttpRequest'

@app.route('/')
def index():
    if not drive_service: return "❌ 認證失敗: 請檢查控制台日誌並重新登入"
    tasks = fetch_db()
    tasks.sort(key=lambda x: x.get('priority', 0), reverse=True)
    return render_template_string(HTML_TEMPLATE, tasks=tasks)

@app.route('/create', methods=['POST'])
def create():
    if 'pdf' not in request.files: return "No file part", 400
    file = request.files['pdf']
    if file.filename == '': return "No selected file", 400

    tasks = fetch_db()
    max_prio = max([t.get('priority', 0) for t in tasks], default=1000)
    
    url, filename = upload_pdf_to_drive(file, file.filename)
    if not url: return "Upload Failed", 500
    
    new_task = {
        'id': str(uuid.uuid4()),
        'title': request.form['title'],
        'description': request.form['description'],
        'priority': max_prio + 100,
        'current_version_url': url,
        'current_filename': filename,
        'last_updated': datetime.datetime.now().strftime('%Y-%m-%d'),
        'versions': [{'file_url': url, 'filename': filename, 'date': datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}],
        'comments': []
    }
    
    tasks.append(new_task)
    save_db(tasks)
    return jsonify({'status': 'ok'}) if is_ajax() else redirect('/')

@app.route('/update/<task_id>', methods=['POST'])
def update(task_id):
    tasks = fetch_db()
    for t in tasks:
        if t['id'] == task_id:
            t['title'] = request.form['title']
            t['description'] = request.form['description']
            t['last_updated'] = datetime.datetime.now().strftime('%Y-%m-%d')
            f = request.files.get('pdf')
            if f and f.filename:
                url, name = upload_pdf_to_drive(f, f.filename)
                t['current_version_url'] = url
                t['versions'].insert(0, {'file_url': url, 'filename': name, 'date': datetime.datetime.now().strftime('%Y-%m-%d %H:%M')})
            break
    save_db(tasks)
    return jsonify({'status': 'ok'}) if is_ajax() else redirect('/')

@app.route('/delete/<task_id>', methods=['POST'])
def delete(task_id):
    tasks = fetch_db()
    tasks = [t for t in tasks if t['id'] != task_id]
    save_db(tasks)
    return redirect('/')

@app.route('/move/<task_id>/<direction>', methods=['POST'])
def move(task_id, direction):
    tasks = fetch_db()
    tasks.sort(key=lambda x: x.get('priority', 0), reverse=True)
    for i, t in enumerate(tasks):
        if t['id'] == task_id:
            if direction == 'up' and i > 0:
                neighbor = tasks[i-1]
                t['priority'], neighbor['priority'] = neighbor['priority'], t['priority']
            elif direction == 'down' and i < len(tasks) - 1:
                neighbor = tasks[i+1]
                t['priority'], neighbor['priority'] = neighbor['priority'], t['priority']
            break
    save_db(tasks)
    return redirect('/')

@app.route('/comment/<task_id>', methods=['POST'])
def comment(task_id):
    tasks = fetch_db()
    for t in tasks:
        if t['id'] == task_id:
            t['comments'].append({'text': request.form['comment'], 'date': datetime.datetime.now().strftime('%m/%d %H:%M')})
            break
    save_db(tasks)
    return jsonify({'status': 'ok'}) if is_ajax() else redirect('/')

if __name__ == '__main__':
    print("🚀 App running. Check browser for login if needed.")
    app.run(debug=True)