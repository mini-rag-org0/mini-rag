import os
import streamlit as st
import requests
import uuid
from langdetect import detect

# 1. إعدادات الصفحة
st.set_page_config(page_title="RAG Chatbot", page_icon="🤖", layout="wide")
st.title("🤖 المساعد الذكي الخاص بالشركة (RAG)")
st.write("اسألني أي شيء عن مستندات الشركة!")

# 2. إعدادات الاتصال
# غيّر البورت لـ 8000 إذا كنت تشغل من Docker، أو 5000 إذا uvicorn مباشر
FASTAPI_HOST = os.getenv("MINIRAG_API_URL", "http://localhost:8000")
# Must match API_KEY on the server; set it before launching Streamlit.
MINIRAG_API_KEY = os.getenv("MINIRAG_API_KEY", "")

# ==============  Sidebar ==============
st.sidebar.header("⚙️ الإعدادات")

# اختيار المشروع
project_id = st.sidebar.number_input("📂 Project ID", min_value=1,
                                     value=int(os.getenv("MINIRAG_PROJECT_ID", "2")), step=1)

# عرض المصادر (Toggle)
show_sources = st.sidebar.toggle("📄 عرض المصادر", value=False,
                                  help="عرض المستندات المستخدمة في الإجابة (مفيد للتطوير والاختبار)")

st.sidebar.divider()

# مسح المحادثة
if st.sidebar.button("🗑️ مسح المحادثة", use_container_width=True):
    # توليد session_id جديد عند مسح المحادثة
    st.session_state.session_id = str(uuid.uuid4())
    st.session_state.messages = []
    st.rerun()

# عدد الرسائل
if "messages" in st.session_state and len(st.session_state.messages) > 0:
    msg_count = len(st.session_state.messages)
    st.sidebar.caption(f"💬 عدد الرسائل: {msg_count}")

# ==============  Session ID ==============
# توليد session_id فريد لكل جلسة Streamlit (مرة واحدة فقط)
if "session_id" not in st.session_state:
    st.session_state.session_id = str(uuid.uuid4())

# عرض الـ session_id في الـ Sidebar (مفيد للتطوير)
st.sidebar.caption(f"🔑 Session: `{st.session_state.session_id[:8]}...`")

# ==============  Language Detection ==============
LANG_MAP = {
    "ar": {"name": "العربية", "flag": "🇸🇦", "instruction": "أجب باللغة العربية."},
    "en": {"name": "English", "flag": "🇺🇸", "instruction": "Reply in English."},
    "fr": {"name": "Français", "flag": "🇫🇷", "instruction": "Répondez en français."},
    "es": {"name": "Español", "flag": "🇪🇸", "instruction": "Responde en español."},
    "tr": {"name": "Türkçe", "flag": "🇹🇷", "instruction": "Türkçe cevap verin."},
}

def detect_language(text: str) -> dict:
    """كشف لغة النص تلقائياً"""
    try:
        lang_code = detect(text)
        if lang_code in LANG_MAP:
            return {"code": lang_code, **LANG_MAP[lang_code]}
        # إذا اكتشف لغة غريبة (مثل fa للفارسي بالخطأ بسبب العامية)، نعتبرها عربية كافتراضي
        return {"code": "ar", **LANG_MAP["ar"]}
    except Exception:
        return {"code": "en", **LANG_MAP["en"]}

# ==============  Sources ==============
def source_label(src: dict) -> str:
    name = src.get("title") or src.get("file_name") or "ملف غير معروف"
    start, end = src.get("page_start"), src.get("page_end")
    if start is None:
        return name
    return f"{name} (ص {start})" if start == end else f"{name} (ص {start}-{end})"


def render_sources(sources, full_prompt=None):
    """Show which file/page each retrieved chunk came from (developer view)."""
    if not sources and not full_prompt:
        return
    with st.expander("📄 المصادر المستخدمة"):
        for src in sources or []:
            st.markdown(f"**{src.get('rank')}.** {source_label(src)} — score `{src.get('score')}`")
        if full_prompt:
            st.caption("النص الكامل المرسل للموديل:")
            st.code(full_prompt, language=None)

# ==============  Chat State ==============
if "messages" not in st.session_state:
    st.session_state.messages = []

# عرض الرسائل السابقة
for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])
        # عرض المصادر للرسائل السابقة إذا الخيار مفعّل
        if show_sources and message["role"] == "assistant":
            render_sources(message.get("sources"), message.get("full_prompt"))

# ==============  Chat Input ==============
if prompt := st.chat_input("بماذا يمكنني مساعدتك اليوم؟"):
    # كشف اللغة
    lang = detect_language(prompt)

    # عرض سؤال المستخدم مع badge اللغة
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(f"{prompt}  `{lang['flag']} {lang['name']}`")

    # إرسال السؤال إلى FastAPI
    with st.chat_message("assistant"):
        with st.spinner("جاري التفكير والبحث في المستندات... 🧠"):
            try:
                api_url = f"{FASTAPI_HOST}/api/v1/nlp/index/answer/{project_id}"

                # نرسل session_id والباك إند يتكفل بجلب الذاكرة من قاعدة البيانات
                response = requests.post(
                    api_url,
                    headers={"X-API-Key": MINIRAG_API_KEY},
                    json={
                        "text": prompt, 
                        "limit": 5,
                        "session_id": st.session_state.session_id,
                        "language_instruction": lang['instruction']
                    },
                    timeout=60
                )

                if response.status_code == 200:
                    data = response.json()
                    answer = data.get("answer", "لم أتمكن من إيجاد إجابة.")
                    full_prompt = data.get("full_prompt", "")
                    sources = data.get("sources", [])

                    st.markdown(answer)

                    # عرض المصادر إذا الخيار مفعّل
                    if show_sources:
                        render_sources(sources, full_prompt)

                    # حفظ في سجل المحادثة المحلي (للعرض فقط)
                    st.session_state.messages.append({
                        "role": "assistant",
                        "content": answer,
                        "sources": sources,
                        "full_prompt": full_prompt or None,
                    })
                elif response.status_code in (401, 503):
                    st.error("🔒 السيرفر رفض الطلب: تأكد من ضبط MINIRAG_API_KEY بنفس قيمة API_KEY على السيرفر.")
                else:
                    error_detail = response.json().get("signal", response.status_code)
                    st.error(f"حدث خطأ في السيرفر: {error_detail}")

            except requests.exceptions.ConnectionError:
                st.error("❌ لا يمكن الاتصال بالسيرفر. هل تأكدت أن FastAPI يعمل؟")
            except requests.exceptions.Timeout:
                st.error("⏱️ انتهت مهلة الانتظار. السيرفر يستغرق وقتاً طويلاً.")