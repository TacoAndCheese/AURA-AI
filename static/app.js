let token = localStorage.getItem("token");
let currentSessionId = null;
let messages = [];
let controller = null;
let currentBotMessageDiv = null;
let currentBotContent = "";
let attachedFiles = []; 

marked.setOptions({ highlight: (code, lang) => hljs.highlight(code, { language: hljs.getLanguage(lang) ? lang : 'plaintext' }).value });

// --- Mobile UI Logic ---
function toggleSidebar() {
    const sidebar = document.getElementById('sidebar');
    const overlay = document.getElementById('mobile-overlay');
    if (window.innerWidth <= 768) {
        sidebar.classList.toggle('open');
        overlay.classList.toggle('show');
    }
}

function useSuggestion(text) {
    document.getElementById('input').value = text;
    sendMessage();
}

// --- Auth Logic ---
function toggleAuth(view) {
    document.querySelectorAll('.auth-box').forEach(el => el.classList.remove('active'));
    document.getElementById(`${view}-view`).classList.add('active');
}

async function login() {
    const email = document.getElementById('login-email').value;
    const password = document.getElementById('login-password').value;
    const formData = new URLSearchParams();
    formData.append('username', email);
    formData.append('password', password);
    const res = await fetch('/token', { method: 'POST', body: formData });
    const data = await res.json();
    if (!res.ok) document.getElementById('login-error').innerText = data.detail || "Login failed";
    else { token = data.access_token; localStorage.setItem("token", token); initApp(); }
}

async function register() {
    const email = document.getElementById('reg-email').value;
    const password = document.getElementById('reg-password').value;
    const res = await fetch('/register', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({email, password})
    });
    const data = await res.json();
    if (!res.ok) document.getElementById('reg-error').innerText = data.detail || "Registration failed";
    else { 
        document.getElementById('login-email').value = email; 
        document.getElementById('login-password').value = password; 
        login(); 
    }
}

function logout() { localStorage.removeItem("token"); location.reload(); }

if (token) initApp();
function initApp() {
    document.getElementById('auth-container').style.display = 'none';
    document.getElementById('chat-app').style.display = 'flex';
    try {
        const payload = JSON.parse(atob(token.split('.')[1]));
        const userEmail = payload.sub;
        
        document.getElementById('user-email').innerText = userEmail;
        const firstLetter = userEmail.charAt(0).toUpperCase();
        document.getElementById('avatar').innerText = firstLetter;
    } catch(e) {
        console.error("Token decode error", e);
    }
    loadSidebar();
}

// --- UI Helpers ---
function autoResize(textarea) {
    textarea.style.height = 'auto';
    textarea.style.height = (textarea.scrollHeight) + 'px';
}

function handleKeyDown(e) {
    if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        sendMessage();
        e.target.style.height = 'auto'; 
    }
}

// --- Export Chat ---
function exportChat() {
    if (messages.length === 0) return alert("No messages to export.");
    let text = "Aura AI Chat Export\n";
    text += `Date: ${new Date().toLocaleString()}\n`;
    text += "----------------------------------------\n\n";
    
    messages.forEach(m => {
        const role = m.role === 'user' ? 'You' : 'Aura AI';
        text += `[${role}]\n${m.content}\n\n`;
    });
    
    const blob = new Blob([text], { type: 'text/plain' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `Aura_Chat_${currentSessionId || 'New'}.txt`;
    a.click();
    URL.revokeObjectURL(url);
}

// --- File Attachments ---
async function handleFileUpload(event) {
    const file = event.target.files[0];
    if (!file) return;

    const formData = new FormData();
    formData.append("file", file);
    const tempId = Date.now();
    addAttachmentChip(tempId, `⏳ Reading ${file.name}...`);

    try {
        const res = await fetch('/upload', {
            method: 'POST',
            headers: { 'Authorization': `Bearer ${token}` },
            body: formData
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail);
        
        removeAttachmentChip(tempId);
        
        // Create a local preview URL for images
        let previewUrl = null;
        if (data.is_image) {
            previewUrl = `data:image/jpeg;base64,${data.base64}`;
        }

        attachedFiles.push({ 
            name: data.filename, 
            text: data.text, 
            isImage: data.is_image, 
            base64: data.base64,
            previewUrl: previewUrl 
        });
        renderAttachments();
    } catch (err) {
        removeAttachmentChip(tempId);
        alert("Upload failed: " + err.message);
    }
    event.target.value = ''; 
}

function addAttachmentChip(id, text) {
    const area = document.getElementById('attachments-area');
    const chip = document.createElement('div');
    chip.className = 'attachment-chip';
    chip.id = `chip-${id}`;
    chip.innerHTML = `<span>${text}</span>`;
    area.appendChild(chip);
}

function removeAttachmentChip(id) {
    const chip = document.getElementById(`chip-${id}`);
    if (chip) chip.remove();
}

function renderAttachments() {
    const area = document.getElementById('attachments-area');
    area.innerHTML = '';
    attachedFiles.forEach((file, index) => {
        const chip = document.createElement('div');
        chip.className = 'attachment-chip';
        chip.innerHTML = `📄 ${file.name} <span class="remove-file" onclick="removeFile(${index})">×</span>`;
        area.appendChild(chip);
    });
}

function removeFile(index) {
    attachedFiles.splice(index, 1);
    renderAttachments();
}

document.getElementById('input').addEventListener('paste', (e) => {
    const pastedText = e.clipboardData.getData('text');
    if (pastedText.length > 500) {
        e.preventDefault();
        const fileName = `Pasted_Text_${Date.now().toString().slice(-4)}.txt`;
        attachedFiles.push({ name: fileName, text: pastedText });
        renderAttachments();
    }
});

// --- Sidebar & Sessions ---
async function loadSidebar() {
    const res = await fetch('/sessions', { headers: {'Authorization': `Bearer ${token}`} });
    const sessions = await res.json();
    const list = document.getElementById('chat-list');
    list.innerHTML = "";
    sessions.forEach(session => {
        const div = document.createElement('div');
        div.className = `chat-item ${session.id === currentSessionId ? 'active' : ''}`;
        const titleSpan = document.createElement('span');
        titleSpan.className = 'chat-title';
        titleSpan.innerText = session.title;
        const delBtn = document.createElement('button');
        delBtn.className = 'delete-btn';
        delBtn.innerHTML = '🗑️';
        titleSpan.onclick = (e) => { e.stopPropagation(); loadSession(session.id); toggleSidebar(); };
        delBtn.onclick = (e) => { e.preventDefault(); e.stopPropagation(); deleteChat(session.id); };
        div.appendChild(titleSpan); div.appendChild(delBtn); list.appendChild(div);
    });
}

async function startNewChat() {
    const res = await fetch('/sessions', { method: 'POST', headers: {'Authorization': `Bearer ${token}`} });
    const session = await res.json();
    loadSession(session.id);
}

async function loadSession(id) {
    currentSessionId = id;
    document.getElementById('chat').innerHTML = "";
    messages = [];
    attachedFiles = []; renderAttachments();
    loadSidebar(); 
    const res = await fetch(`/sessions/${id}`, { headers: {'Authorization': `Bearer ${token}`} });
    const history = await res.json();
    messages = history;
    
    const welcome = document.getElementById('welcome-screen');
    if (messages.length === 0 && welcome) {
        document.getElementById('chat').appendChild(welcome);
    } else if (welcome) {
        welcome.remove();
    }
    
    messages.forEach(msg => appendMessage(msg.role, msg.content));
}

async function deleteChat(id) {
    if (!confirm("Delete this chat permanently?")) return;
    await fetch(`/sessions/${id}`, { method: 'DELETE', headers: {'Authorization': `Bearer ${token}`} });
    if (currentSessionId === id) {
        currentSessionId = null; 
        document.getElementById('chat').innerHTML = ""; 
        messages = [];
        // Restore welcome screen if deleted
        const welcomeHTML = `
            <div class="welcome-screen" id="welcome-screen">
                <div class="welcome-logo">✨</div>
                <h1>How can I help you today?</h1>
                <div class="suggestions">
                    <div class="suggestion-card" onclick="useSuggestion('Write a Python script to scrape a website.')">Write a Python script...</div>
                    <div class="suggestion-card" onclick="useSuggestion('Explain quantum computing in simple terms.')">Explain quantum computing...</div>
                    <div class="suggestion-card" onclick="useSuggestion('Create a 7-day workout plan for beginners.')">Create a workout plan...</div>
                </div>
            </div>`;
        document.getElementById('chat').innerHTML = welcomeHTML;
    }
    loadSidebar();
}

// --- Rendering Messages ---
function appendMessage(role, content, files = []) {
    const welcome = document.getElementById('welcome-screen');
    if (welcome) welcome.remove();

    const row = document.createElement('div');
    row.className = `message-row ${role}`;
    
    const avatar = document.createElement('div');
    avatar.className = `msg-avatar ${role}`;
    avatar.innerText = role === 'user' ? 'U' : 'AI';

    const contentDiv = document.createElement('div');
    contentDiv.className = 'message-content';
    
    if (role === 'user') {
        let displayText = content;
        if (content.includes("[USER_IMAGE]")) {
            displayText = content.split("[USER_IMAGE]")[0].trim();
        } else if (content.includes("--- File: ")) {
            displayText = content.split("--- File: ")[0].replace("I have attached some files. Please use them as context for my message.\nUser Message: ", "").replace("(See attached files)", "").trim();
        }
        
        contentDiv.innerHTML = `<div>${displayText}</div>`;

        if (files.length > 0) {
            files.forEach(file => {
                if (file.isImage && file.previewUrl) {
                    contentDiv.innerHTML += `
                        <div style="margin-top: 10px;">
                            <img src="${file.previewUrl}" style="max-width: 100%; max-height: 200px; border-radius: 8px; border: 1px solid rgba(255,255,255,0.2);" alt="${file.name}">
                        </div>`;
                } else {
                    contentDiv.innerHTML += `<div class="msg-attachment">📄 ${file.name}</div>`;
                }
            });
        } else if (content.includes("--- File: ")) {
            const parts = content.split('--- File: ');
            for (let i = 1; i < parts.length; i++) {
                const fileName = parts[i].split(' ---')[0];
                contentDiv.innerHTML += `<div class="msg-attachment">📄 ${fileName}</div>`;
            }
        }

    } else {
        contentDiv.innerHTML = marked.parse(content);
    }
    
    row.appendChild(avatar);
    row.appendChild(contentDiv);
    document.getElementById('chat').appendChild(row);
    
    const container = document.getElementById('chat-container');
    const isNearBottom = container.scrollHeight - container.scrollTop - container.clientHeight < 100;
    if (isNearBottom) {
        container.scrollTop = container.scrollHeight;
    }
    
    return contentDiv;
}

// --- Send Message ---
async function sendMessage() {
    if (!currentSessionId) {
        const res = await fetch('/sessions', { method: 'POST', headers: {'Authorization': `Bearer ${token}`} });
        const session = await res.json();
        currentSessionId = session.id;
    }

    let text = document.getElementById('input').value.trim();
    if (!text && attachedFiles.length === 0) return;

    document.getElementById('input').value = '';
    document.getElementById('input').style.height = 'auto';
    document.getElementById('sendBtn').style.display = 'none';
    document.getElementById('stopBtn').style.display = 'flex';

    let actualPrompt = text;
    let filesToDisplay = [...attachedFiles]; 
    
    if (attachedFiles.length > 0) {
        const imageFile = attachedFiles.find(f => f.isImage);
        
        if (imageFile) {
            actualPrompt = `${text || "Modify this image"} [USER_IMAGE]${imageFile.base64}`;
        } else {
            let fileContext = "";
            attachedFiles.forEach(f => {
                fileContext += `\n\n--- File: ${f.name} ---\n${f.text}`;
            });
            actualPrompt = `I have attached some files. Please use them as context for my message.\nUser Message: ${text || "(See attached files)"}\n${fileContext}`;
        }
        
        attachedFiles = [];
        renderAttachments();
    }

    messages.push({ role: 'user', content: actualPrompt });
    appendMessage('user', actualPrompt, filesToDisplay);
    
    currentBotContent = "";
    currentBotMessageDiv = appendMessage('bot', '<div class="typing-indicator"><span></span><span></span><span></span></div>');

    controller = new AbortController();
    
    try {
        const response = await fetch('/chat', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
            body: JSON.stringify({ session_id: currentSessionId, messages: messages }),
            signal: controller.signal
        });

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';

        while (true) {
            const { done, value } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true });
            const lines = buffer.split('\n');
            buffer = lines.pop();

            for (const line of lines) {
                if (line.startsWith('data: ')) {
                    const data = line.slice(6);
                    if (data === '[DONE]') {
                        messages.push({ role: 'assistant', content: currentBotContent });
                        loadSidebar();
                        break;
                    }
                    try {
                        const parsed = JSON.parse(data);
                        if (parsed.error) {
                            currentBotMessageDiv.innerHTML = `<div class="limit-alert">⚠️ ${parsed.error}</div>`;
                        } else if (parsed.token) {
                            if (currentBotContent === "" && currentBotMessageDiv.innerHTML.includes('typing-indicator')) {
                                currentBotMessageDiv.innerHTML = "";
                            }
                            currentBotContent += parsed.token;
                            currentBotMessageDiv.innerHTML = marked.parse(currentBotContent);
                        }
                    } catch (e) { }
                }
            }
        }
    } catch (err) {
        if (err.name === 'AbortError') {
            currentBotMessageDiv.innerHTML += '<br><em>(Stopped)</em>';
            messages.push({ role: 'assistant', content: currentBotContent });
        }
    } finally {
        document.getElementById('sendBtn').style.display = 'flex';
        document.getElementById('stopBtn').style.display = 'none';
        controller = null;
        const container = document.getElementById('chat-container');
        container.scrollTop = container.scrollHeight;
    }
}

function stopStream() { if (controller) controller.abort(); }