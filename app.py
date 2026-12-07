import os
import re
import gc
import gzip
import hashlib
import sqlite3
import secrets
import shutil
import time
import threading
import subprocess
import mimetypes
from urllib.parse import urlparse, parse_qs
from datetime import datetime, timedelta, timezone
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, jsonify, make_response, send_file
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

mimetypes.add_type('video/mp4', '.mp4')
mimetypes.add_type('video/mp4', '.m4v')
mimetypes.add_type('video/webm', '.webm')
mimetypes.add_type('video/quicktime', '.mov')
mimetypes.add_type('video/x-matroska', '.mkv')
mimetypes.add_type('video/x-msvideo', '.avi')
mimetypes.add_type('video/3gpp', '.3gp')
mimetypes.add_type('video/mp2t', '.ts')

app = Flask(__name__)
app.secret_key = os.environ.get('FLASK_SECRET_KEY', 'elite_study_super_secret_gold_key_@2026_v3')
app.permanent_session_lifetime = timedelta(days=365)
app.config['MAX_CONTENT_LENGTH'] = None
app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 86400

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, 'static', 'uploads')
CHUNK_FOLDER = os.path.join(BASE_DIR, 'uploads_chunks')
for sub in ['banners', 'videos', 'pdfs', 'avatars', 'thumbnails', 'qualities']:
    os.makedirs(os.path.join(UPLOAD_FOLDER, sub), exist_ok=True)
os.makedirs(os.path.join(BASE_DIR, 'static', 'images'), exist_ok=True)
os.makedirs(os.path.join(BASE_DIR, 'templates'), exist_ok=True)
os.makedirs(CHUNK_FOLDER, exist_ok=True)

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
DB_PATH = os.path.join(BASE_DIR, 'elite_study.db')
KEYS_TXT_PATH = os.path.join(BASE_DIR, '10000_access_keys.txt')
KEY_VALIDITY_SECONDS = 30 * 3600

# Chat Zero-Cache & Auto-Purge Limits (Render Free/Starter Safe)
CHAT_TTL_SECONDS = 12 * 3600       # 12 hours auto-delete
NOTIFICATION_TTL_SECONDS = 24 * 3600 # 24 hours auto-delete
CHAT_MAX_MESSAGES = 250            # Max total chat rows stored in DB
CHAT_MAX_BYTES = 180 * 1024        # ~180 KB max total chat text storage before FIFO auto-eviction

# Uptime & Health Check Configuration (Render / UptimeRobot Lifetime Friendly)
APP_START_TS = time.time()
DEFAULT_RENDER_URL = 'https://edu-x-elite-in.onrender.com'
UPTIME_PING_SECRET = os.environ.get('UPTIME_PING_SECRET', '').strip()

# Background Self-Ping Keepalive Thread for Render Free/Starter Web Service
KEEPALIVE_URL = (
    os.environ.get('KEEPALIVE_URL')
    or os.environ.get('RENDER_EXTERNAL_URL')
    or DEFAULT_RENDER_URL
).strip().rstrip('/')
try:
    KEEPALIVE_INTERVAL = max(30, int(os.environ.get('KEEPALIVE_INTERVAL_SECONDS', '240')))
except ValueError:
    KEEPALIVE_INTERVAL = 240
_KEEPALIVE_STARTED = False
_KEEPALIVE_LOCK = threading.Lock()

ASSEMBLE_JOBS = {}
ASSEMBLE_LOCK = threading.Lock()
_LAST_CLEANUP_TS = 0.0
_LAST_CHAT_PURGE_TS = 0.0

CATEGORY_LABELS = {
    'class_10': 'Class 10',
    'class_11': 'Class 11',
    'class_12': 'Class 12',
    'jee': 'JEE',
    'neet': 'NEET',
}

HIERARCHICAL_PORTALS = {
    'class_10': {
        'Science': ['Physics', 'Chemistry', 'Biology'],
        'Social Science (SST)': ['History', 'Civics (Political Science)', 'Geography', 'Economics'],
    }
}

SYLLABUS_BY_CATEGORY = {
    'class_10': {
        'Syllabus & Blueprint': [
            'Complete Class 10 Latest CBSE Syllabus & Exam Pattern',
            'Deleted Topics & Marking Scheme Guide'
        ],
        'Mathematics': [
            'Ch 1: Real Numbers',
            'Ch 2: Polynomials',
            'Ch 3: Pair of Linear Equations in Two Variables',
            'Ch 4: Quadratic Equations',
            'Ch 5: Arithmetic Progressions',
            'Ch 6: Triangles',
            'Ch 7: Coordinate Geometry',
            'Ch 8: Introduction to Trigonometry',
            'Ch 9: Some Applications of Trigonometry',
            'Ch 10: Circles',
            'Ch 11: Areas Related to Circles',
            'Ch 12: Surface Areas and Volumes',
            'Ch 13: Statistics',
            'Ch 14: Probability'
        ],
        'Physics': [
            'Ch 1: Light – Reflection and Refraction',
            'Ch 2: The Human Eye and the Colourful World',
            'Ch 3: Electricity',
            'Ch 4: Magnetic Effects of Electric Current'
        ],
        'Chemistry': [
            'Ch 1: Chemical Reactions and Equations',
            'Ch 2: Acids, Bases and Salts',
            'Ch 3: Metals and Non-metals',
            'Ch 4: Carbon and its Compounds'
        ],
        'Biology': [
            'Ch 1: Life Processes',
            'Ch 2: Control and Coordination',
            'Ch 3: How do Organisms Reproduce?',
            'Ch 4: Heredity',
            'Ch 5: Our Environment'
        ],
        'History': [
            'Ch 1: The Rise of Nationalism in Europe',
            'Ch 2: Nationalism in India',
            'Ch 3: The Making of a Global World',
            'Ch 4: The Age of Industrialisation',
            'Ch 5: Print Culture and the Modern World'
        ],
        'Civics (Political Science)': [
            'Ch 1: Power Sharing',
            'Ch 2: Federalism',
            'Ch 3: Gender, Religion and Caste',
            'Ch 4: Political Parties',
            'Ch 5: Outcomes of Democracy'
        ],
        'Geography': [
            'Ch 1: Resources and Development',
            'Ch 2: Forest and Wildlife Resources',
            'Ch 3: Water Resources',
            'Ch 4: Agriculture',
            'Ch 5: Minerals and Energy Resources',
            'Ch 6: Manufacturing Industries',
            'Ch 7: Lifelines of National Economy'
        ],
        'Economics': [
            'Ch 1: Development',
            'Ch 2: Sectors of the Indian Economy',
            'Ch 3: Money and Credit',
            'Ch 4: Globalisation and the Indian Economy',
            'Ch 5: Consumer Rights (Project & Case Study)'
        ],
        'English': [
            'First Flight (Prose): A Letter to God & Nelson Mandela',
            'First Flight (Prose): Two Stories About Flying & Anne Frank',
            'First Flight (Prose): Glimpses of India & Mijbil the Otter',
            'First Flight (Prose): Madam Rides the Bus, Sermon at Benares & Proposal',
            'First Flight (Poetry): Complete Poems Collection',
            'Footprints Without Feet: Complete Supplementary Chapters',
            'English Grammar & Creative Writing Skills'
        ],
        'Hindi': [
            'क्षितिज (गद्य खंड) - सभी अध्याय',
            'क्षितिज (काव्य खंड) - सभी अध्याय',
            'कृतिका - सभी अध्याय',
            'स्पर्श एवं संचयन (Course B)',
            'हिंदी व्याकरण एवं लेखन कौशल'
        ],
        'Information Technology (IT)': [
            'Part A: Employability Skills (Units 1 to 5)',
            'Part B Unit 1: Digital Documentation (Advanced)',
            'Part B Unit 2: Electronic Spreadsheet (Advanced)',
            'Part B Unit 3: Database Management System (DBMS)',
            'Part B Unit 4: Web Applications and Security'
        ]
    },
    'class_11': {
        'Syllabus & Roadmap': [
            'Class 11 Complete Syllabus & Study Plan',
            'Important Formulas & NCERT Highlights'
        ],
        'Physics': [
            'Ch 1: Units and Measurements',
            'Ch 2: Motion in a Straight Line',
            'Ch 3: Motion in a Plane',
            'Ch 4: Laws of Motion',
            'Ch 5: Work, Energy and Power',
            'Ch 6: System of Particles and Rotational Motion',
            'Ch 7: Gravitation',
            'Ch 8: Mechanical Properties of Solids',
            'Ch 9: Mechanical Properties of Fluids',
            'Ch 10: Thermal Properties of Matter & Thermodynamics',
            'Ch 11: Kinetic Theory, Oscillations & Waves'
        ],
        'Chemistry': [
            'Ch 1: Some Basic Concepts of Chemistry',
            'Ch 2: Structure of Atom',
            'Ch 3: Classification of Elements & Periodicity',
            'Ch 4: Chemical Bonding and Molecular Structure',
            'Ch 5: Thermodynamics',
            'Ch 6: Equilibrium',
            'Ch 7: Redox Reactions',
            'Ch 8: Organic Chemistry – Some Basic Principles & Techniques',
            'Ch 9: Hydrocarbons'
        ],
        'Mathematics': [
            'Ch 1: Sets',
            'Ch 2: Relations and Functions',
            'Ch 3: Trigonometric Functions',
            'Ch 4: Complex Numbers and Quadratic Equations',
            'Ch 5: Linear Inequalities',
            'Ch 6: Permutations and Combinations',
            'Ch 7: Binomial Theorem',
            'Ch 8: Sequences and Series',
            'Ch 9: Straight Lines',
            'Ch 10: Conic Sections',
            'Ch 11: Introduction to Three Dimensional Geometry',
            'Ch 12: Limits and Derivatives',
            'Ch 13: Statistics & Probability'
        ],
        'Biology': [
            'Ch 1: The Living World',
            'Ch 2: Biological Classification',
            'Ch 3: Plant Kingdom',
            'Ch 4: Animal Kingdom',
            'Ch 5: Morphology of Flowering Plants',
            'Ch 6: Anatomy of Flowering Plants',
            'Ch 7: Structural Organisation in Animals',
            'Ch 8: Cell: The Unit of Life',
            'Ch 9: Biomolecules',
            'Ch 10: Cell Cycle and Cell Division',
            'Ch 11: Photosynthesis in Higher Plants',
            'Ch 12: Respiration in Plants',
            'Ch 13: Plant Growth and Development',
            'Ch 14: Breathing and Exchange of Gases',
            'Ch 15: Body Fluids and Circulation',
            'Ch 16: Excretory Products and their Elimination',
            'Ch 17: Locomotion and Movement',
            'Ch 18: Neural Control and Coordination',
            'Ch 19: Chemical Coordination and Integration'
        ]
    },
    'class_12': {
        'Syllabus & Board Planner': [
            'Class 12 Board Syllabus, Blueprint & Weightage',
            'Sample Paper & PYQ Strategy'
        ],
        'Physics': [
            'Ch 1: Electric Charges and Fields',
            'Ch 2: Electrostatic Potential and Capacitance',
            'Ch 3: Current Electricity',
            'Ch 4: Moving Charges and Magnetism',
            'Ch 5: Magnetism and Matter',
            'Ch 6: Electromagnetic Induction',
            'Ch 7: Alternating Current',
            'Ch 8: Electromagnetic Waves',
            'Ch 9: Ray Optics and Optical Instruments',
            'Ch 10: Wave Optics',
            'Ch 11: Dual Nature of Radiation and Matter',
            'Ch 12: Atoms',
            'Ch 13: Nuclei',
            'Ch 14: Semiconductor Electronics: Materials, Devices & Simple Circuits'
        ],
        'Chemistry': [
            'Ch 1: Solutions',
            'Ch 2: Electrochemistry',
            'Ch 3: Chemical Kinetics',
            'Ch 4: The d and f Block Elements',
            'Ch 5: Coordination Compounds',
            'Ch 6: Haloalkanes and Haloarenes',
            'Ch 7: Alcohols, Phenols and Ethers',
            'Ch 8: Aldehydes, Ketones and Carboxylic Acids',
            'Ch 9: Amines',
            'Ch 10: Biomolecules'
        ],
        'Mathematics': [
            'Ch 1: Relations and Functions',
            'Ch 2: Inverse Trigonometric Functions',
            'Ch 3: Matrices',
            'Ch 4: Determinants',
            'Ch 5: Continuity and Differentiability',
            'Ch 6: Applications of Derivatives',
            'Ch 7: Integrals',
            'Ch 8: Applications of Integrals',
            'Ch 9: Differential Equations',
            'Ch 10: Vector Algebra',
            'Ch 11: Three Dimensional Geometry',
            'Ch 12: Linear Programming',
            'Ch 13: Probability'
        ],
        'Biology': [
            'Ch 1: Sexual Reproduction in Flowering Plants',
            'Ch 2: Human Reproduction',
            'Ch 3: Reproductive Health',
            'Ch 4: Principles of Inheritance and Variation',
            'Ch 5: Molecular Basis of Inheritance',
            'Ch 6: Evolution',
            'Ch 7: Human Health and Disease',
            'Ch 8: Microbes in Human Welfare',
            'Ch 9: Biotechnology: Principles and Processes',
            'Ch 10: Biotechnology and its Applications',
            'Ch 11: Organisms and Populations',
            'Ch 12: Ecosystem',
            'Ch 13: Biodiversity and Conservation'
        ]
    },
    'jee': {
        'JEE Strategy & PYQs': [
            'JEE Main & Advanced Complete Syllabus & Weightage',
            'Chapter-wise PYQ Practice & Test Series'
        ],
        'Physics (JEE)': [
            'Kinematics & Laws of Motion',
            'Work, Power, Energy & Circular Motion',
            'Center of Mass, Momentum & Rotational Motion',
            'Gravitation, Properties of Matter & Thermodynamics',
            'SHM & Waves',
            'Electrostatics & Current Electricity',
            'Magnetism & EMI / AC',
            'Ray Optics, Wave Optics & Modern Physics'
        ],
        'Chemistry (JEE)': [
            'Mole Concept, Atomic Structure & Chemical Bonding',
            'Thermodynamics, Equilibrium & Electrochemistry',
            'Chemical Kinetics & Solutions',
            'Periodic Table & Coordination Compounds',
            'GOC, Isomerism & Hydrocarbons',
            'Haloalkanes, Alcohols, Carbonyls, Amines & Biomolecules'
        ],
        'Mathematics (JEE)': [
            'Quadratic Equations, Sequences & Complex Numbers',
            'Trigonometry, Straight Lines & Conic Sections',
            'Matrices, Determinants, P&C & Binomial Theorem',
            'Functions, Limits, Continuity & Differentiability',
            'AOD, Indefinite & Definite Integration, Differential Equations',
            'Vectors, 3D Geometry & Probability'
        ]
    },
    'neet': {
        'NEET Strategy & NCERT Line-by-Line': [
            'NEET UG Latest Syllabus & NCERT High-Yield Topics',
            'NCERT Exemplar, Assertion-Reason & Mock Tests'
        ],
        'Biology (Botany & Zoology)': [
            'Diversity in Living World & Structural Organisation',
            'Cell Structure, Biomolecules & Cell Division',
            'Plant Physiology (Photosynthesis, Respiration, Growth)',
            'Human Physiology (All 7 Systems)',
            'Reproduction in Plants & Humans',
            'Genetics & Molecular Basis of Inheritance',
            'Evolution, Human Health & Biotechnology',
            'Ecology & Biodiversity'
        ],
        'Physics (NEET)': [
            'Units, Kinematics & Laws of Motion',
            'Work, Energy, Power & Rotational Motion',
            'Gravitation, Solids, Fluids & Thermal Physics',
            'SHM & Waves',
            'Electrostatics, Current Electricity & Magnetism',
            'EMI, AC, Optics, Dual Nature, Atoms, Nuclei & Semiconductors'
        ],
        'Chemistry (NEET)': [
            'Physical Chemistry: Mole, Equilibrium, Kinetics, Electrochemistry, Solutions, Thermo',
            'Inorganic Chemistry: Bonding, Periodicity, Coordination, d & f Block',
            'Organic Chemistry: GOC, Hydrocarbons, Haloalkanes, Alcohols, Aldehydes/Ketones, Amines, Biomolecules'
        ]
    }
}

_BLOCKED_PATTERNS = [
    r'\b(madarchod|maderchod|mc|bhenchod|behenchod|bc|bhosdike|bhosdi|bsdk|chutiya|chutiye|chuitya|gandu|gaand|lund|lauda|loda|lavde|chut|randi|randwa|harami|haramkhor|kamina|kamine|kutta|kutti|saala|saale|suar|tatti|tatte|jhaat|jhatu|mutth|muth|chudai|chodna|chodu|chod|sex|sexy|porn|pornhub|xvideos|xnxx|nude|nudes|naked|boobs|tits|dick|cock|pussy|vagina|penis|fuck|fucking|fucker|motherfucker|bitch|bastard|slut|whore|asshole|blowjob|handjob|masturbat\w*|horny|erotic|xxx|hentai|rape|rapist|molest\w*)\b',
    r'(मादरचोद|बहनचोद|भोसड़ी|भोसडीके|चूतिया|गांडू|गांड|लंड|लौड़ा|चूत|रंडी|हरामी|कमीना|कमीने|साला|चुदाई|चोद|सेक्स|नंगी|नंगा|पोर्न)',
]
_COMPILED_MOD_REGEX = [re.compile(pat, re.IGNORECASE) for pat in _BLOCKED_PATTERNS]


def _contains_abusive_or_sexual_content(text):
    if not text:
        return False
    norm = re.sub(r'[\s._\-*#@!$%^&()+=~`]+', ' ', str(text)).strip()
    collapsed = re.sub(r'(.)\s{2,}', r'\1 ', norm)
    for rx in _COMPILED_MOD_REGEX:
        if rx.search(norm) or rx.search(collapsed):
            return True
    return False


def _compute_device_fingerprint():
    ua = (request.headers.get('User-Agent') or '').strip()
    lang = (request.headers.get('Accept-Language') or '').strip()
    platform = (request.headers.get('Sec-CH-UA-Platform') or '').strip()
    mobile = (request.headers.get('Sec-CH-UA-Mobile') or '').strip()
    client_fp = (request.headers.get('X-Device-FP') or '').strip()[:64]
    raw = f"{ua}|{lang}|{platform}|{mobile}|{client_fp}"
    return hashlib.sha256(raw.encode('utf-8', errors='ignore')).hexdigest()[:32]


def _is_device_blocked(conn, fp):
    if not fp:
        return False
    row = conn.execute("SELECT id FROM blocked_devices WHERE device_fp = ?", (fp,)).fetchone()
    return bool(row)


def _block_user_and_device_permanently(conn, user_id, fp, reason='3x Chat Abuse/Sexual Content Violation'):
    conn.execute(
        "UPDATE users SET is_blocked = 1, chat_warnings = 3 WHERE id = ? AND is_admin = 0",
        (user_id,)
    )
    if fp:
        conn.execute(
            "INSERT OR REPLACE INTO blocked_devices (device_fp, user_id, reason, blocked_at) VALUES (?, ?, ?, ?)",
            (fp, user_id, reason, time.time())
        )


def _is_external_url(val):
    if not val:
        return False
    s = str(val).strip()
    return bool(re.match(r'^(https?:)?//', s, re.IGNORECASE) or s.lstrip().lower().startswith('<iframe'))


def _extract_youtube_video_id(raw_url):
    raw = (raw_url or '').strip()
    if not raw:
        return ''
    if raw.lstrip().lower().startswith('<iframe'):
        m = re.search(r'src=["\']([^"\']+)["\']', raw, flags=re.IGNORECASE)
        if m:
            raw = m.group(1).strip()
    if not re.match(r'^https?://', raw, re.IGNORECASE):
        raw = ('https:' + raw) if raw.startswith('//') else ('https://' + raw)

    parsed = urlparse(raw)
    host = (parsed.netloc or '').lower()
    path = (parsed.path or '').strip()
    qs = parse_qs(parsed.query or '')

    if not any(d in host for d in ('youtube.com', 'youtu.be', 'youtube-nocookie.com')):
        return ''

    vid = ''
    if 'youtu.be' in host:
        vid = path.lstrip('/').split('/')[0]
    elif path.startswith('/watch'):
        vid = (qs.get('v') or [''])[0]
    elif '/live/' in path:
        vid = path.split('/live/', 1)[1].split('/')[0]
    elif '/embed/' in path:
        vid = path.split('/embed/', 1)[1].split('/')[0]
    elif '/shorts/' in path:
        vid = path.split('/shorts/', 1)[1].split('/')[0]
    elif '/v/' in path:
        vid = path.split('/v/', 1)[1].split('/')[0]
    elif qs.get('v'):
        vid = qs['v'][0]

    vid = (vid or '').split('?')[0].split('&')[0].split('#')[0]
    return re.sub(r'[^A-Za-z0-9_-]', '', vid or '')


def _parse_external_media_url(raw_url, media_kind='video'):
    raw = (raw_url or '').strip()
    if not raw:
        return {
            'is_external': False,
            'raw_url': '',
            'embed_url': '',
            'open_url': '',
            'provider': '',
            'youtube_id': '',
            'is_direct_video': False,
            'is_hls': False
        }

    if raw.lstrip().lower().startswith('<iframe'):
        m = re.search(r'src=["\']([^"\']+)["\']', raw, flags=re.IGNORECASE)
        if m:
            raw = m.group(1).strip()

    if not re.match(r'^https?://', raw, re.IGNORECASE):
        if raw.startswith('//'):
            raw = 'https:' + raw
        else:
            raw = 'https://' + raw

    parsed = urlparse(raw)
    host = (parsed.netloc or '').lower()
    path = (parsed.path or '').strip()
    qs = parse_qs(parsed.query or '')

    if 'youtube.com' in host or 'youtu.be' in host or 'youtube-nocookie.com' in host:
        clean_vid = _extract_youtube_video_id(raw)
        if clean_vid:
            return {
                'is_external': True,
                'raw_url': raw,
                'embed_url': f'https://www.youtube.com/embed/{clean_vid}?autoplay=1&mute=0&controls=1&fs=1&iv_load_policy=3&modestbranding=1&rel=0&playsinline=1&enablejsapi=1',
                'open_url': f'https://www.youtube.com/watch?v={clean_vid}',
                'provider': 'youtube',
                'youtube_id': clean_vid,
                'is_direct_video': False,
                'is_hls': False
            }

        if '/live_stream' in path and qs.get('channel'):
            ch_id = re.sub(r'[^A-Za-z0-9_-]', '', qs['channel'][0])
            return {
                'is_external': True,
                'raw_url': raw,
                'embed_url': f'https://www.youtube.com/embed/live_stream?channel={ch_id}&autoplay=1&mute=1&controls=0&disablekb=1&fs=0&iv_load_policy=3&modestbranding=1&rel=0&playsinline=1&enablejsapi=1',
                'open_url': raw,
                'provider': 'youtube',
                'youtube_id': '',
                'is_direct_video': False,
                'is_hls': False
            }

        if path.rstrip('/').endswith('/live'):
            return {
                'is_external': True,
                'raw_url': raw,
                'embed_url': raw,
                'open_url': raw,
                'provider': 'youtube',
                'youtube_id': '',
                'is_direct_video': False,
                'is_hls': False
            }

    if 'vimeo.com' in host:
        m = re.search(r'/(\d+)', path)
        if m:
            return {
                'is_external': True,
                'raw_url': raw,
                'embed_url': f'https://player.vimeo.com/video/{m.group(1)}?autoplay=1',
                'open_url': raw,
                'provider': 'vimeo',
                'youtube_id': '',
                'is_direct_video': False,
                'is_hls': False
            }

    if 'drive.google.com' in host:
        m = re.search(r'/file/d/([^/]+)', path)
        fid = m.group(1) if m else (qs.get('id') or [''])[0]
        if fid:
            return {
                'is_external': True,
                'raw_url': raw,
                'embed_url': f'https://drive.google.com/file/d/{fid}/preview',
                'open_url': f'https://drive.google.com/file/d/{fid}/view',
                'provider': 'gdrive',
                'youtube_id': '',
                'is_direct_video': False,
                'is_hls': False
            }

    if 'dropbox.com' in host:
        direct_db = re.sub(r'[?&]dl=0', '', raw)
        sep = '&' if '?' in direct_db else '?'
        return {
            'is_external': True,
            'raw_url': raw,
            'embed_url': direct_db + sep + 'raw=1',
            'open_url': raw,
            'provider': 'dropbox',
            'youtube_id': '',
            'is_direct_video': (media_kind == 'video' and any(path.lower().endswith(e) for e in ('.mp4', '.webm', '.mov', '.m4v'))),
            'is_hls': False
        }

    lower_path = path.lower()
    is_hls = lower_path.endswith('.m3u8')
    is_direct = any(lower_path.endswith(ext) for ext in ('.mp4', '.webm', '.ogg', '.mov', '.mkv', '.m4v', '.m3u8'))
    return {
        'is_external': True,
        'raw_url': raw,
        'embed_url': raw,
        'open_url': raw,
        'provider': 'direct' if is_direct else 'web',
        'youtube_id': '',
        'is_direct_video': is_direct,
        'is_hls': is_hls
    }


def _safe_video_filename(raw_name):
    raw = (raw_name or '').strip()
    _, ext = os.path.splitext(raw)
    clean_ext = re.sub(r'[^A-Za-z0-9.]', '', ext.lower())
    if not clean_ext or len(clean_ext) > 8:
        clean_ext = '.mp4'
    base = secure_filename(os.path.splitext(raw)[0]) or 'lecture_video'
    return f"{base}{clean_ext}"


def _normalize_key_code(raw_code):
    if not raw_code:
        return ''
    s = str(raw_code).strip().upper()
    for ch in ['–', '—', '−', ' ']:
        s = s.replace(ch, '-')
    while '--' in s:
        s = s.replace('--', '-')
    return s.strip('-')


def _normalize_category(raw_cat, title=''):
    val = (raw_cat or '').strip().lower()
    aliases = {
        '10': 'class_10', 'class 10': 'class_10', 'class_10': 'class_10', '10th': 'class_10',
        '11': 'class_11', 'class 11': 'class_11', 'class_11': 'class_11', '11th': 'class_11',
        '12': 'class_12', 'class 12': 'class_12', 'class_12': 'class_12', '12th': 'class_12',
        'jee': 'jee', 'jee main': 'jee', 'jee advanced': 'jee',
        'neet': 'neet', 'neet ug': 'neet',
    }
    if val in aliases:
        return aliases[val]
    t = (title or '').lower()
    if 'neet' in t:
        return 'neet'
    if 'jee' in t:
        return 'jee'
    if '12' in t:
        return 'class_12'
    if '11' in t:
        return 'class_11'
    return 'class_10'


_DB_PRAGMAS_INITIALIZED = False
_DB_WRITE_LOCK = threading.RLock()


def get_db():
    global _DB_PRAGMAS_INITIALIZED
    conn = sqlite3.connect(DB_PATH, timeout=45, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 45000")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA cache_size = -1500")
    conn.execute("PRAGMA temp_store = MEMORY")
    if not _DB_PRAGMAS_INITIALIZED:
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            conn.execute("PRAGMA auto_vacuum = INCREMENTAL")
            _DB_PRAGMAS_INITIALIZED = True
        except sqlite3.OperationalError:
            pass
    return conn


def _run_db_write_with_retry(fn, max_retries=5):
    for attempt in range(max_retries):
        try:
            with _DB_WRITE_LOCK:
                return fn()
        except sqlite3.OperationalError as exc:
            if 'locked' in str(exc).lower() and attempt < max_retries - 1:
                time.sleep(0.15 * (attempt + 1))
                continue
            raise


import json as _json


def _ensure_notifications_schema(conn):
    ncols = [r[1] for r in conn.execute("PRAGMA table_info(notifications)").fetchall()]
    if 'created_ts' not in ncols:
        conn.execute("ALTER TABLE notifications ADD COLUMN created_ts REAL DEFAULT NULL")
        conn.execute("UPDATE notifications SET created_ts = ? WHERE created_ts IS NULL", (time.time(),))
    if 'dismissed_by_users' not in ncols:
        conn.execute("ALTER TABLE notifications ADD COLUMN dismissed_by_users TEXT DEFAULT '[]'")


def _purge_expired_notifications(conn):
    _ensure_notifications_schema(conn)
    cutoff_ts = time.time() - NOTIFICATION_TTL_SECONDS
    conn.execute(
        "DELETE FROM notifications WHERE created_ts IS NOT NULL AND created_ts < ?",
        (cutoff_ts,)
    )
    conn.execute(
        "DELETE FROM notifications WHERE created_ts IS NULL AND created_at < datetime('now', '-24 hours')"
    )
    conn.execute("""
        DELETE FROM notifications
        WHERE id NOT IN (
            SELECT id FROM notifications ORDER BY id DESC LIMIT 60
        )
    """)


def _enforce_chat_zero_cache_limits(conn, force=False):
    global _LAST_CHAT_PURGE_TS
    now_ts = time.time()
    if not force and (now_ts - _LAST_CHAT_PURGE_TS) < 20:
        return
    _LAST_CHAT_PURGE_TS = now_ts

    cutoff_ts = now_ts - CHAT_TTL_SECONDS
    conn.execute(
        "DELETE FROM chat_messages WHERE created_ts IS NOT NULL AND created_ts < ?",
        (cutoff_ts,)
    )
    conn.execute(
        "DELETE FROM chat_messages WHERE created_ts IS NULL AND created_at < datetime('now', '-12 hours')"
    )

    conn.execute(f"""
        DELETE FROM chat_messages
        WHERE id NOT IN (
            SELECT id FROM chat_messages ORDER BY id DESC LIMIT {CHAT_MAX_MESSAGES}
        )
    """)

    total_bytes_row = conn.execute("SELECT COALESCE(SUM(LENGTH(content)), 0) as total_b FROM chat_messages").fetchone()
    total_bytes = int(total_bytes_row['total_b'] if total_bytes_row else 0)
    if total_bytes > CHAT_MAX_BYTES:
        excess = total_bytes - int(CHAT_MAX_BYTES * 0.75)
        oldest = conn.execute("SELECT id, LENGTH(content) as sz FROM chat_messages ORDER BY id ASC").fetchall()
        freed = 0
        del_ids = []
        for r in oldest:
            del_ids.append(r['id'])
            freed += int(r['sz'] or 0) + 64
            if freed >= excess:
                break
        if del_ids:
            placeholders = ','.join('?' for _ in del_ids)
            conn.execute(f"DELETE FROM chat_messages WHERE id IN ({placeholders})", del_ids)


def _auto_purge_stale_cache_and_storage(force=False):
    global _LAST_CLEANUP_TS
    now_ts = time.time()
    if not force and (now_ts - _LAST_CLEANUP_TS) < 180:
        return
    _LAST_CLEANUP_TS = now_ts

    try:
        if os.path.isdir(CHUNK_FOLDER):
            for entry in os.listdir(CHUNK_FOLDER):
                p = os.path.join(CHUNK_FOLDER, entry)
                try:
                    if os.path.isdir(p) and (force or (now_ts - os.path.getmtime(p)) > 3600):
                        shutil.rmtree(p, ignore_errors=True)
                except OSError:
                    pass

        q_dir = os.path.join(UPLOAD_FOLDER, 'qualities')
        if os.path.isdir(q_dir):
            for entry in os.listdir(q_dir):
                fp = os.path.join(q_dir, entry)
                try:
                    if os.path.isfile(fp):
                        age = now_ts - os.path.getmtime(fp)
                        if force or ('.tmp.' in entry and age > 900) or age > 43200:
                            os.remove(fp)
                except OSError:
                    pass

        with ASSEMBLE_LOCK:
            done_keys = [k for k, v in ASSEMBLE_JOBS.items() if v.get('status') in ('done', 'error')]
            if len(done_keys) > 20:
                for k in done_keys[:-10]:
                    ASSEMBLE_JOBS.pop(k, None)

        with _DB_WRITE_LOCK:
            conn = get_db()
            try:
                _enforce_chat_zero_cache_limits(conn, force=True)
                _purge_expired_notifications(conn)
                conn.execute("PRAGMA incremental_vacuum(100)")
                conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
                conn.commit()
                if force:
                    conn.execute("VACUUM")
            finally:
                conn.close()
        gc.collect()
    except Exception:
        pass


def _parse_live_stream_url(raw_url):
    parsed = _parse_external_media_url(raw_url, media_kind='video')
    return {
        'is_live': parsed['is_external'],
        'raw_url': parsed['raw_url'],
        'embed_url': parsed['embed_url'],
        'open_url': parsed.get('open_url', parsed['raw_url']),
        'youtube_id': parsed.get('youtube_id', ''),
        'provider': parsed.get('provider', ''),
        'is_direct_video': parsed['is_direct_video'],
        'is_hls': parsed['is_hls']
    }


def _normalize_rel_upload(stored_path, folder_name):
    if not stored_path or _is_external_url(stored_path):
        return ''
    raw = str(stored_path).strip().replace('\\', '/')
    for prefix in [
        f'/static/uploads/{folder_name}/',
        f'static/uploads/{folder_name}/',
        f'uploads/{folder_name}/',
        f'/{folder_name}/',
        f'{folder_name}/',
    ]:
        if raw.startswith(prefix):
            raw = raw[len(prefix):]
            break
    raw = raw.lstrip('/')
    basename = os.path.basename(raw)
    if basename in ('', '.', '..'):
        return ''
    return basename


def _resolve_media_disk_path(stored_path, folder_name):
    if _is_external_url(stored_path):
        return '', ''
    fname = _normalize_rel_upload(stored_path, folder_name)
    if not fname:
        return '', ''
    primary = os.path.join(app.config['UPLOAD_FOLDER'], folder_name, fname)
    if os.path.isfile(primary) and os.path.getsize(primary) > 0:
        return fname, primary

    fallback_dirs = [
        os.path.join(app.config['UPLOAD_FOLDER'], folder_name),
        app.config['UPLOAD_FOLDER'],
        os.path.join(BASE_DIR, 'static', folder_name),
    ]
    target_lower = fname.lower()
    for d in fallback_dirs:
        if not os.path.isdir(d):
            continue
        direct = os.path.join(d, fname)
        if os.path.isfile(direct) and os.path.getsize(direct) > 0:
            if d != os.path.join(app.config['UPLOAD_FOLDER'], folder_name):
                try:
                    shutil.copy2(direct, primary)
                    return fname, primary
                except OSError:
                    return fname, direct
            return fname, direct
        try:
            for entry in os.listdir(d):
                if entry.lower() == target_lower:
                    cand = os.path.join(d, entry)
                    if os.path.isfile(cand) and os.path.getsize(cand) > 0:
                        if d != os.path.join(app.config['UPLOAD_FOLDER'], folder_name):
                            try:
                                shutil.copy2(cand, os.path.join(app.config['UPLOAD_FOLDER'], folder_name, entry))
                                return entry, os.path.join(app.config['UPLOAD_FOLDER'], folder_name, entry)
                            except OSError:
                                return entry, cand
                        return entry, cand
        except OSError:
            pass
    return fname, ''


def _remove_upload_file(rel_url):
    if not rel_url or _is_external_url(rel_url):
        return
    clean_rel = str(rel_url).lstrip('/')
    if clean_rel.startswith('static/'):
        full_path = os.path.join(BASE_DIR, clean_rel.replace('/', os.sep))
        if os.path.isfile(full_path) and 'default_banner' not in full_path:
            try:
                os.remove(full_path)
            except OSError:
                pass


def _format_seconds_duration(total_seconds):
    try:
        sec = int(round(float(total_seconds)))
    except (TypeError, ValueError):
        return ''
    if sec <= 0:
        return ''
    hrs = sec // 3600
    mins = (sec % 3600) // 60
    rem_sec = sec % 60
    if hrs > 0:
        return f"{hrs}h {mins:02d}m {rem_sec:02d}s"
    return f"{mins}m {rem_sec:02d}s"


def _detect_video_duration_from_disk(disk_path):
    if not disk_path or not os.path.isfile(disk_path):
        return ''
    try:
        import importlib
        mutagen_module = importlib.import_module('mutagen')
        MutagenFile = getattr(mutagen_module, 'File')
        mf = MutagenFile(disk_path)
        if mf and getattr(mf, 'info', None) and getattr(mf.info, 'length', 0):
            fmt = _format_seconds_duration(mf.info.length)
            if fmt:
                return fmt
    except Exception:
        pass
    return ''


def _migrate_flat_sst_and_science_to_grouped(cursor):
    courses = cursor.execute("SELECT id, category FROM courses").fetchall()
    for c in courses:
        cid = c['id']
        cat = (c['category'] or 'class_10').strip().lower()
        if cat != 'class_10':
            continue

        subjs = cursor.execute("SELECT id, name, parent_subject FROM subjects WHERE course_id = ?", (cid,)).fetchall()
        name_to_row = {r['name'].strip().lower(): r for r in subjs}

        legacy_map = {
            'science - physics': ('Science', 'Physics'),
            'science - chemistry': ('Science', 'Chemistry'),
            'science - biology': ('Science', 'Biology'),
            'sst - history': ('Social Science (SST)', 'History'),
            'sst - geography': ('Social Science (SST)', 'Geography'),
            'sst - civics (political science)': ('Social Science (SST)', 'Civics (Political Science)'),
            'sst - economics': ('Social Science (SST)', 'Economics'),
        }

        for old_lower, (parent_lbl, clean_child) in legacy_map.items():
            if old_lower in name_to_row:
                old_row = name_to_row[old_lower]
                target_existing = name_to_row.get(clean_child.lower())
                if target_existing and target_existing['id'] != old_row['id']:
                    cursor.execute("UPDATE chapters SET subject_id = ? WHERE subject_id = ?", (target_existing['id'], old_row['id']))
                    cursor.execute("UPDATE materials SET subject_id = ? WHERE subject_id = ?", (target_existing['id'], old_row['id']))
                    cursor.execute("DELETE FROM subjects WHERE id = ?", (old_row['id'],))
                else:
                    cursor.execute(
                        "UPDATE subjects SET name = ?, parent_subject = ? WHERE id = ?",
                        (clean_child, parent_lbl, old_row['id'])
                    )

        for parent_lbl, children in HIERARCHICAL_PORTALS.get('class_10', {}).items():
            for ch_subj in children:
                cursor.execute(
                    "UPDATE subjects SET parent_subject = ? WHERE course_id = ? AND LOWER(TRIM(name)) = LOWER(TRIM(?)) AND (parent_subject IS NULL OR TRIM(parent_subject) = '')",
                    (parent_lbl, cid, ch_subj)
                )


def _repair_orphan_materials_and_chapters(cursor):
    subjects = cursor.execute("SELECT id, name FROM subjects").fetchall()
    for s in subjects:
        sid = s['id']
        chapters = cursor.execute("SELECT id FROM chapters WHERE subject_id = ? ORDER BY id ASC", (sid,)).fetchall()
        if not chapters:
            cursor.execute("INSERT INTO chapters (subject_id, name) VALUES (?, ?)", (sid, 'Chapter 1: All Lectures & Notes'))
            default_ch_id = cursor.lastrowid
        else:
            default_ch_id = chapters[0]['id']

        cursor.execute(
            """UPDATE materials
               SET chapter_id = ?
               WHERE subject_id = ?
                 AND (chapter_id IS NULL OR chapter_id NOT IN (SELECT id FROM chapters WHERE subject_id = ?))""",
            (default_ch_id, sid, sid)
        )


def _fetch_materials_for_chapter_smart(cur, chapter_id):
    _repair_orphan_materials_and_chapters(cur)
    ch_row = cur.execute("SELECT id, subject_id, name FROM chapters WHERE id = ?", (chapter_id,)).fetchone()
    if not ch_row:
        return []

    rows = cur.execute(
        "SELECT * FROM materials WHERE chapter_id = ? AND subject_id = ? ORDER BY id ASC",
        (chapter_id, ch_row['subject_id'])
    ).fetchall()
    if rows:
        return rows

    direct_ch_rows = cur.execute(
        "SELECT * FROM materials WHERE chapter_id = ? ORDER BY id ASC",
        (chapter_id,)
    ).fetchall()
    if direct_ch_rows:
        for m in direct_ch_rows:
            cur.execute("UPDATE materials SET subject_id = ? WHERE id = ?", (ch_row['subject_id'], m['id']))
        return cur.execute(
            "SELECT * FROM materials WHERE chapter_id = ? AND subject_id = ? ORDER BY id ASC",
            (chapter_id, ch_row['subject_id'])
        ).fetchall()

    subj_row = cur.execute("SELECT id, course_id, name FROM subjects WHERE id = ?", (ch_row['subject_id'],)).fetchone()
    if subj_row:
        same_ch_rows = cur.execute(
            """SELECT m.*
               FROM materials m
               JOIN chapters c ON m.chapter_id = c.id
               JOIN subjects s ON m.subject_id = s.id
               WHERE s.course_id = ?
                 AND LOWER(TRIM(s.name)) = LOWER(TRIM(?))
                 AND LOWER(TRIM(c.name)) = LOWER(TRIM(?))
               ORDER BY m.id ASC""",
            (subj_row['course_id'], subj_row['name'], ch_row['name'])
        ).fetchall()
        if same_ch_rows:
            for m in same_ch_rows:
                cur.execute(
                    "UPDATE materials SET subject_id = ?, chapter_id = ? WHERE id = ?",
                    (subj_row['id'], chapter_id, m['id'])
                )
            return cur.execute(
                "SELECT * FROM materials WHERE chapter_id = ? AND subject_id = ? ORDER BY id ASC",
                (chapter_id, subj_row['id'])
            ).fetchall()

    return []


def _write_keys_txt_file(cursor):
    rows = cursor.execute("SELECT key_code FROM access_keys ORDER BY id ASC").fetchall()
    lines = [r[0].strip() for r in rows if r[0] and r[0].strip()]
    with open(KEYS_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + ("\n" if lines else ""))


def seed_access_keys(cursor, count=10000):
    file_keys = []
    if os.path.isfile(KEYS_TXT_PATH):
        try:
            with open(KEYS_TXT_PATH, "r", encoding="utf-8") as f:
                for line in f:
                    norm = _normalize_key_code(line)
                    if norm:
                        file_keys.append(norm)
        except Exception:
            file_keys = []

    existing = {
        _normalize_key_code(r[0])
        for r in cursor.execute("SELECT key_code FROM access_keys").fetchall()
        if r[0]
    }
    generated = 0

    for fk in file_keys:
        if fk not in existing:
            existing.add(fk)
            cursor.execute("INSERT OR IGNORE INTO access_keys (key_code, is_used) VALUES (?, 0)", (fk,))
            generated += 1

    target = max(count, len(existing))
    attempts = 0
    max_attempts = target * 12
    while len(existing) < target and attempts < max_attempts:
        attempts += 1
        code = f"ELITE-{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}-{secrets.token_hex(1).upper()}"
        if code not in existing:
            existing.add(code)
            cursor.execute("INSERT OR IGNORE INTO access_keys (key_code, is_used) VALUES (?, 0)", (code,))
            generated += 1

    _write_keys_txt_file(cursor)
    return generated


def _get_site_logo_url(conn=None):
    close_after = False
    if conn is None:
        conn = get_db()
        close_after = True
    try:
        row = conn.execute("SELECT logo_path FROM site_settings WHERE id = 1").fetchone()
        val = (row['logo_path'] if row and 'logo_path' in row.keys() else '') or '/static/images/elite_logo.jpg'
        clean = val.strip()
        if _is_external_url(clean):
            return clean
        if clean.startswith('/static/'):
            disk_p = os.path.join(BASE_DIR, clean.lstrip('/').replace('/', os.sep))
            if os.path.isfile(disk_p):
                return clean
        fallback = '/static/images/elite_logo.jpg'
        if os.path.isfile(os.path.join(BASE_DIR, 'static', 'images', 'elite_logo.jpg')):
            return fallback
        return ''
    finally:
        if close_after:
            conn.close()


def init_db():
    conn = get_db()
    c = conn.cursor()

    c.execute("""CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    full_name TEXT NOT NULL,
                    password TEXT NOT NULL,
                    avatar_path TEXT DEFAULT '',
                    is_admin INTEGER DEFAULT 0,
                    is_blocked INTEGER DEFAULT 0,
                    is_unlocked INTEGER DEFAULT 0,
                    chat_warnings INTEGER DEFAULT 0,
                    last_device_fp TEXT DEFAULT '',
                    last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )""")

    cols = [r[1] for r in c.execute("PRAGMA table_info(users)").fetchall()]
    if 'avatar_path' not in cols:
        c.execute("ALTER TABLE users ADD COLUMN avatar_path TEXT DEFAULT ''")
    if 'unlock_expires_at' not in cols:
        c.execute("ALTER TABLE users ADD COLUMN unlock_expires_at REAL DEFAULT NULL")
    if 'active_key_code' not in cols:
        c.execute("ALTER TABLE users ADD COLUMN active_key_code TEXT DEFAULT ''")
    if 'chat_warnings' not in cols:
        c.execute("ALTER TABLE users ADD COLUMN chat_warnings INTEGER DEFAULT 0")
    if 'last_device_fp' not in cols:
        c.execute("ALTER TABLE users ADD COLUMN last_device_fp TEXT DEFAULT ''")

    c.execute("""CREATE TABLE IF NOT EXISTS blocked_devices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    device_fp TEXT UNIQUE NOT NULL,
                    user_id INTEGER DEFAULT NULL,
                    reason TEXT DEFAULT 'Abuse / Policy Violation',
                    blocked_at REAL NOT NULL
                )""")

    c.execute("""CREATE TABLE IF NOT EXISTS site_settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    screenshot_blocker INTEGER DEFAULT 0,
                    logo_path TEXT DEFAULT '/static/images/elite_logo.jpg',
                    live_stream_url TEXT DEFAULT '',
                    live_stream_title TEXT DEFAULT 'LIVE CLASS STREAM',
                    live_stream_banner TEXT DEFAULT '',
                    live_course_id INTEGER DEFAULT NULL
                )""")
    scols = [r[1] for r in c.execute("PRAGMA table_info(site_settings)").fetchall()]
    if 'logo_path' not in scols:
        c.execute("ALTER TABLE site_settings ADD COLUMN logo_path TEXT DEFAULT '/static/images/elite_logo.jpg'")
    if 'live_stream_url' not in scols:
        c.execute("ALTER TABLE site_settings ADD COLUMN live_stream_url TEXT DEFAULT ''")
    if 'live_stream_title' not in scols:
        c.execute("ALTER TABLE site_settings ADD COLUMN live_stream_title TEXT DEFAULT 'LIVE CLASS STREAM'")
    if 'live_stream_banner' not in scols:
        c.execute("ALTER TABLE site_settings ADD COLUMN live_stream_banner TEXT DEFAULT ''")
    if 'live_course_id' not in scols:
        c.execute("ALTER TABLE site_settings ADD COLUMN live_course_id INTEGER DEFAULT NULL")
    c.execute("INSERT OR IGNORE INTO site_settings (id, screenshot_blocker, logo_path, live_stream_url, live_stream_title, live_stream_banner, live_course_id) VALUES (1, 0, '/static/images/elite_logo.jpg', '', 'LIVE CLASS STREAM', '', NULL)")
    c.execute("UPDATE site_settings SET logo_path = '/static/images/elite_logo.jpg' WHERE id = 1 AND (logo_path IS NULL OR logo_path = '')")

    c.execute("""CREATE TABLE IF NOT EXISTS courses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    category TEXT DEFAULT 'class_10',
                    description TEXT,
                    tag TEXT DEFAULT 'New',
                    validity TEXT DEFAULT '30 Mar 2027',
                    banner_path TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )""")

    ccols = [r[1] for r in c.execute("PRAGMA table_info(courses)").fetchall()]
    if 'category' not in ccols:
        c.execute("ALTER TABLE courses ADD COLUMN category TEXT DEFAULT 'class_10'")
    if 'tag' not in ccols:
        c.execute("ALTER TABLE courses ADD COLUMN tag TEXT DEFAULT 'New'")
    if 'validity' not in ccols:
        c.execute("ALTER TABLE courses ADD COLUMN validity TEXT DEFAULT '30 Mar 2027'")
    if 'live_url' not in ccols:
        c.execute("ALTER TABLE courses ADD COLUMN live_url TEXT DEFAULT ''")
    if 'live_title' not in ccols:
        c.execute("ALTER TABLE courses ADD COLUMN live_title TEXT DEFAULT ''")
    if 'live_banner' not in ccols:
        c.execute("ALTER TABLE courses ADD COLUMN live_banner TEXT DEFAULT ''")

    c.execute("""CREATE TABLE IF NOT EXISTS subjects (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    course_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    parent_subject TEXT DEFAULT '',
                    FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE CASCADE
                )""")
    sub_cols = [r[1] for r in c.execute("PRAGMA table_info(subjects)").fetchall()]
    if 'parent_subject' not in sub_cols:
        c.execute("ALTER TABLE subjects ADD COLUMN parent_subject TEXT DEFAULT ''")

    c.execute("""CREATE TABLE IF NOT EXISTS chapters (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    subject_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    FOREIGN KEY(subject_id) REFERENCES subjects(id) ON DELETE CASCADE
                )""")

    c.execute("""CREATE TABLE IF NOT EXISTS materials (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    subject_id INTEGER NOT NULL,
                    chapter_id INTEGER DEFAULT NULL,
                    title TEXT NOT NULL,
                    material_type TEXT DEFAULT 'lecture',
                    video_path TEXT,
                    pdf_path TEXT,
                    thumb_path TEXT DEFAULT '',
                    duration TEXT DEFAULT 'Video Lecture',
                    views INTEGER DEFAULT 0,
                    likes INTEGER DEFAULT 0,
                    dislikes INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(subject_id) REFERENCES subjects(id) ON DELETE CASCADE
                )""")

    mcols = [r[1] for r in c.execute("PRAGMA table_info(materials)").fetchall()]
    if 'chapter_id' not in mcols:
        c.execute("ALTER TABLE materials ADD COLUMN chapter_id INTEGER DEFAULT NULL")
    if 'material_type' not in mcols:
        c.execute("ALTER TABLE materials ADD COLUMN material_type TEXT DEFAULT 'lecture'")
    if 'thumb_path' not in mcols:
        c.execute("ALTER TABLE materials ADD COLUMN thumb_path TEXT DEFAULT ''")
    if 'views' not in mcols:
        c.execute("ALTER TABLE materials ADD COLUMN views INTEGER DEFAULT 0")
    if 'dislikes' not in mcols:
        c.execute("ALTER TABLE materials ADD COLUMN dislikes INTEGER DEFAULT 0")

    _migrate_flat_sst_and_science_to_grouped(c)
    _repair_orphan_materials_and_chapters(c)

    c.execute("""CREATE TABLE IF NOT EXISTS user_reactions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    material_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    reaction TEXT NOT NULL,
                    UNIQUE(material_id, user_id)
                )""")

    c.execute("""CREATE TABLE IF NOT EXISTS comments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    material_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    username TEXT NOT NULL,
                    parent_id INTEGER DEFAULT NULL,
                    content TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )""")

    c.execute("""CREATE TABLE IF NOT EXISTS comment_likes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    comment_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    UNIQUE(comment_id, user_id)
                )""")

    c.execute("""CREATE TABLE IF NOT EXISTS chat_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    room_type TEXT NOT NULL DEFAULT 'public',
                    sender_id INTEGER NOT NULL,
                    recipient_id INTEGER DEFAULT NULL,
                    content TEXT NOT NULL,
                    created_ts REAL DEFAULT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )""")
    chat_cols = [r[1] for r in c.execute("PRAGMA table_info(chat_messages)").fetchall()]
    if 'created_ts' not in chat_cols:
        c.execute("ALTER TABLE chat_messages ADD COLUMN created_ts REAL DEFAULT NULL")
        c.execute("UPDATE chat_messages SET created_ts = ? WHERE created_ts IS NULL", (time.time(),))

    c.execute("""CREATE TABLE IF NOT EXISTS notifications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    message TEXT NOT NULL,
                    course_id INTEGER DEFAULT NULL,
                    subject_id INTEGER DEFAULT NULL,
                    chapter_id INTEGER DEFAULT NULL,
                    material_id INTEGER DEFAULT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )""")

    ncols = [r[1] for r in c.execute("PRAGMA table_info(notifications)").fetchall()]
    for col_name, col_def in [
        ('course_id', 'INTEGER DEFAULT NULL'),
        ('subject_id', 'INTEGER DEFAULT NULL'),
        ('chapter_id', 'INTEGER DEFAULT NULL'),
        ('material_id', 'INTEGER DEFAULT NULL')
    ]:
        if col_name not in ncols:
            c.execute(f"ALTER TABLE notifications ADD COLUMN {col_name} {col_def}")

    c.execute("""CREATE TABLE IF NOT EXISTS access_keys (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    key_code TEXT UNIQUE NOT NULL,
                    is_used INTEGER DEFAULT 0,
                    used_by TEXT DEFAULT NULL,
                    used_by_user_id INTEGER DEFAULT NULL,
                    used_at REAL DEFAULT NULL,
                    expires_at REAL DEFAULT NULL
                )""")
    ak_cols = [r[1] for r in c.execute("PRAGMA table_info(access_keys)").fetchall()]
    if 'used_by_user_id' not in ak_cols:
        c.execute("ALTER TABLE access_keys ADD COLUMN used_by_user_id INTEGER DEFAULT NULL")
    if 'used_at' not in ak_cols:
        c.execute("ALTER TABLE access_keys ADD COLUMN used_at REAL DEFAULT NULL")
    if 'expires_at' not in ak_cols:
        c.execute("ALTER TABLE access_keys ADD COLUMN expires_at REAL DEFAULT NULL")

    c.execute("SELECT * FROM users WHERE username = 'admin'")
    if not c.fetchone():
        c.execute(
            "INSERT INTO users (username, full_name, password, is_admin, is_unlocked) VALUES (?, ?, ?, 1, 1)",
            ('admin', 'Elite Admin', generate_password_hash('admin123'))
        )

    total_keys_now = c.execute("SELECT COUNT(*) FROM access_keys").fetchone()[0]
    if total_keys_now < 10000:
        seed_access_keys(c, count=10000)
    elif not os.path.isfile(KEYS_TXT_PATH):
        _write_keys_txt_file(c)

    if c.execute("SELECT COUNT(*) FROM notifications").fetchone()[0] == 0:
        c.execute(
            "INSERT INTO notifications (title, message) VALUES (?, ?)",
            ("Welcome to ELITE STUDY!", "Batches & Chapters open hain; Lectures, DPP aur PDFs 30h key se unlock hote hain.")
        )

    _purge_expired_notifications(conn)
    conn.commit()
    conn.close()


init_db()


def _ensure_perf_indexes():
    try:
        conn = get_db()
        conn.execute("CREATE INDEX IF NOT EXISTS idx_subjects_course ON subjects(course_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_chapters_subject ON chapters(subject_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_materials_chapter ON materials(chapter_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_materials_subject ON materials(subject_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_comments_material ON comments(material_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_chat_room ON chat_messages(room_type, id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_chat_ts ON chat_messages(created_ts)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_chat_private ON chat_messages(sender_id, recipient_id, id)")
        conn.commit()
        conn.close()
    except Exception:
        pass


_ensure_perf_indexes()


def _ping_self_once():
    target = (
        os.environ.get('KEEPALIVE_URL')
        or os.environ.get('RENDER_EXTERNAL_URL')
        or DEFAULT_RENDER_URL
    ).strip().rstrip('/')
    if not target:
        port_val = os.environ.get('PORT', '5000')
        target = f"http://127.0.0.1:{port_val}"
    ping_url = f"{target}/health"
    try:
        import urllib.request
        headers = {'User-Agent': 'ELITE-STUDY-UptimeRobot-Keepalive/1.0'}
        if UPTIME_PING_SECRET:
            headers['X-Uptime-Secret'] = UPTIME_PING_SECRET
        req = urllib.request.Request(ping_url, headers=headers, method='GET')
        with urllib.request.urlopen(req, timeout=15) as resp:
            _ = resp.status
    except Exception:
        pass


def _keepalive_worker():
    time.sleep(15)
    while True:
        _ping_self_once()
        time.sleep(KEEPALIVE_INTERVAL)


def _start_keepalive_thread():
    global _KEEPALIVE_STARTED
    flag = (os.environ.get('ENABLE_KEEPALIVE', '1') or '1').strip().lower()
    if flag in ('0', 'false', 'no', 'off'):
        return
    with _KEEPALIVE_LOCK:
        if _KEEPALIVE_STARTED:
            return
        _KEEPALIVE_STARTED = True
        t = threading.Thread(target=_keepalive_worker, name='UptimeKeepaliveThread', daemon=True)
        t.start()


_start_keepalive_thread()


def _format_uptime(seconds_float):
    sec = max(0, int(seconds_float))
    days = sec // 86400
    hrs = (sec % 86400) // 3600
    mins = (sec % 3600) // 60
    rem_s = sec % 60
    if days > 0:
        return f"{days}d {hrs}h {mins}m {rem_s}s"
    if hrs > 0:
        return f"{hrs}h {mins}m {rem_s}s"
    return f"{mins}m {rem_s}s"


def _build_health_payload(source='health'):
    t0 = time.perf_counter()
    db_ok = False
    db_err = ''
    try:
        conn = get_db()
        conn.execute("SELECT 1").fetchone()
        conn.close()
        db_ok = True
    except Exception as exc:
        db_err = str(exc)[:120]

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    uptime_sec = round(max(0.0, time.time() - APP_START_TS), 2)
    status_code = 200 if db_ok else 503
    payload = {
        'status': 'ok' if db_ok else 'degraded',
        'alive': True,
        'db_ok': db_ok,
        'source': source,
        'service': 'elite-study-web',
        'platform': 'render',
        'uptime_seconds': uptime_sec,
        'uptime_human': _format_uptime(uptime_sec),
        'latency_ms': latency_ms,
        'timestamp_utc': datetime.now(timezone.utc).isoformat()
    }
    if db_err:
        payload['db_error'] = db_err
    return payload, status_code


@app.route('/health', methods=['GET', 'HEAD', 'POST', 'OPTIONS'])
@app.route('/healthz', methods=['GET', 'HEAD', 'POST', 'OPTIONS'])
@app.route('/api/health', methods=['GET', 'HEAD', 'OPTIONS'])
@app.route('/ping', methods=['GET', 'HEAD', 'POST', 'OPTIONS'])
@app.route('/uptime', methods=['GET', 'HEAD', 'POST', 'OPTIONS'])
def health_and_uptime_check():
    ua = (request.headers.get('User-Agent') or '').lower()
    is_uptime_bot = any(bot in ua for bot in ('uptimerobot', 'render', 'cron-job', 'betteruptime', 'freshping'))
    if UPTIME_PING_SECRET and not is_uptime_bot:
        provided = (
            request.headers.get('X-Uptime-Secret')
            or request.args.get('secret')
            or ''
        ).strip()
        if provided and provided != UPTIME_PING_SECRET:
            return jsonify({'status': 'unauthorized', 'alive': False}), 401

    if request.method in ('HEAD', 'OPTIONS'):
        payload, code = _build_health_payload(source='head_monitor')
        resp = make_response('', 200 if request.method == 'OPTIONS' else code)
        resp.headers['X-App-Alive'] = '1'
        resp.headers['X-Uptime-Seconds'] = str(payload['uptime_seconds'])
        resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        return resp

    payload, code = _build_health_payload(source='uptime_monitor')
    resp = jsonify(payload)
    resp.status_code = code
    resp.headers['X-App-Alive'] = '1'
    resp.headers['X-Uptime-Seconds'] = str(payload['uptime_seconds'])
    resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    return resp


@app.after_request
def _compress_and_cache_response(response):
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    if request.path.startswith('/static/'):
        response.headers['Cache-Control'] = 'public, max-age=604800, immutable'
    elif request.path.startswith('/stream/video/'):
        response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        return response
    else:
        response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        response.headers['Pragma'] = 'no-cache'

    accept_enc = request.headers.get('Accept-Encoding', '')
    if (
        'gzip' in accept_enc.lower()
        and response.status_code == 200
        and not response.direct_passthrough
        and 'Content-Encoding' not in response.headers
    ):
        ctype = (response.headers.get('Content-Type') or '').lower()
        if any(t in ctype for t in ('text/', 'application/json', 'application/javascript')):
            raw_data = response.get_data()
            if len(raw_data) > 512:
                gz_data = gzip.compress(raw_data, compresslevel=6)
                response.set_data(gz_data)
                response.headers['Content-Encoding'] = 'gzip'
                response.headers['Content-Length'] = str(len(gz_data))
                response.headers['Vary'] = 'Accept-Encoding'
    return response


def _sync_user_unlock_expiry(conn, user_row):
    if not user_row:
        return False, 0
    if user_row['is_admin'] == 1:
        return True, -1
    if user_row['is_unlocked'] != 1:
        return False, 0
    exp = user_row['unlock_expires_at'] if 'unlock_expires_at' in user_row.keys() else None
    now_ts = time.time()
    if exp is None:
        exp = now_ts + KEY_VALIDITY_SECONDS
        try:
            with _DB_WRITE_LOCK:
                conn.execute("UPDATE users SET unlock_expires_at = ? WHERE id = ?", (exp, user_row['id']))
                conn.commit()
        except sqlite3.OperationalError:
            pass
    remaining = int(float(exp) - now_ts)
    if remaining <= 0:
        try:
            with _DB_WRITE_LOCK:
                conn.execute(
                    "UPDATE users SET is_unlocked = 0, unlock_expires_at = NULL WHERE id = ?",
                    (user_row['id'],)
                )
                conn.commit()
        except sqlite3.OperationalError:
            pass
        return False, 0
    return True, remaining


@app.errorhandler(500)
def internal_server_error(e):
    if request.path.startswith('/api/') or request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify({'success': False, 'message': 'Server error aaya, kripya dobara try karein.'}), 500
    return "Internal Server Error", 500


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            if request.path.startswith('/api/'):
                return jsonify({'success': False, 'message': 'Login required'}), 401
            return redirect(url_for('auth'))
        session.permanent = True
        fp = _compute_device_fingerprint()
        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE id = ?", (session['user_id'],)).fetchone()
        if not user or user['is_blocked'] == 1:
            conn.close()
            session.clear()
            msg = "Aapka account permanently BLOCK kar diya gaya hai. Sirf Admin hi unblock kar sakta hai."
            if request.path.startswith('/api/'):
                return jsonify({'success': False, 'blocked': True, 'message': msg}), 403
            return redirect(url_for('auth', error=msg))

        if user['is_admin'] != 1 and _is_device_blocked(conn, fp):
            conn.close()
            session.clear()
            msg = "Ye Phone/Device permanently BLOCK hai. Naya account bhi is device par allowed nahi hai."
            if request.path.startswith('/api/'):
                return jsonify({'success': False, 'blocked': True, 'message': msg}), 403
            return redirect(url_for('auth', error=msg))

        conn.close()
        return f(*args, **kwargs)
    return decorated


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session or session.get('is_admin') != 1:
            return jsonify({'success': False, 'message': 'Admin access required'}), 403
        conn = get_db()
        user = conn.execute("SELECT is_admin, is_blocked FROM users WHERE id = ?", (session['user_id'],)).fetchone()
        conn.close()
        if not user or user['is_admin'] != 1 or user['is_blocked'] == 1:
            session.clear()
            return jsonify({'success': False, 'message': 'Admin access revoked'}), 403
        return f(*args, **kwargs)
    return decorated


def _get_or_create_quality_rendition(disk_path, fname, quality):
    q = (quality or '720p').strip().lower()
    if q not in ('240p', '360p', '480p'):
        return disk_path
    height_map = {'240p': '240', '360p': '360', '480p': '480'}
    crf_map = {'240p': '32', '360p': '30', '480p': '28'}
    ffmpeg_bin = shutil.which('ffmpeg')

    base_no_ext = os.path.splitext(fname)[0]
    q_dir = os.path.join(app.config['UPLOAD_FOLDER'], 'qualities')
    os.makedirs(q_dir, exist_ok=True)
    out_file = os.path.join(q_dir, f"{base_no_ext}_{q}.mp4")
    tmp_file = os.path.join(q_dir, f"{base_no_ext}_{q}.tmp.mp4")

    if os.path.isfile(out_file) and os.path.getsize(out_file) > 10240:
        return out_file

    if ffmpeg_bin and not os.path.isfile(tmp_file):
        def _run_ffmpeg():
            try:
                cmd = [
                    ffmpeg_bin, '-nostdin', '-y', '-i', disk_path,
                    '-vf', f"scale=-2:{height_map[q]}",
                    '-c:v', 'libx264', '-preset', 'veryfast', '-crf', crf_map[q],
                    '-c:a', 'aac', '-b:a', '96k',
                    '-movflags', '+faststart',
                    tmp_file
                ]
                subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3600)
                if os.path.isfile(tmp_file) and os.path.getsize(tmp_file) > 10240:
                    os.replace(tmp_file, out_file)
                elif os.path.isfile(tmp_file):
                    os.remove(tmp_file)
            except Exception:
                try:
                    if os.path.isfile(tmp_file):
                        os.remove(tmp_file)
                except OSError:
                    pass

        threading.Thread(target=_run_ffmpeg, daemon=True).start()

    return disk_path


@app.route('/stream/video/<path:filename>')
@login_required
def stream_video(filename):
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (session['user_id'],)).fetchone()
    has_access, _ = _sync_user_unlock_expiry(conn, user)
    conn.close()
    if not has_access:
        return jsonify({'success': False, 'message': '30h Access Key required'}), 403

    fname, disk_path = _resolve_media_disk_path(filename, 'videos')
    if not fname or not disk_path or not os.path.isfile(disk_path):
        return "Video file not found on server", 404

    req_q = (request.args.get('q') or '720p').strip().lower()
    serve_path = _get_or_create_quality_rendition(disk_path, fname, req_q)

    mime_type, _ = mimetypes.guess_type(serve_path)
    if not mime_type:
        mime_type = 'video/mp4'

    file_size = os.path.getsize(serve_path)
    range_header = request.headers.get('Range')
    if range_header:
        m = re.match(r'bytes=(\d*)-(\d*)', range_header.strip(), re.IGNORECASE)
        if m:
            start_s, end_s = m.group(1), m.group(2)
            try:
                if start_s == '' and end_s != '':
                    suffix_len = int(end_s)
                    start = max(0, file_size - suffix_len)
                    end = file_size - 1
                else:
                    start = int(start_s) if start_s else 0
                    end = int(end_s) if end_s else file_size - 1
            except ValueError:
                start, end = 0, file_size - 1

            if start >= file_size or start < 0:
                bad_resp = make_response('', 416)
                bad_resp.headers['Content-Range'] = f'bytes */{file_size}'
                return bad_resp

            end = min(end, file_size - 1)
            chunk_len = end - start + 1

            def _generate_range(path, offset, length):
                with open(path, 'rb') as vf:
                    vf.seek(offset)
                    remaining = length
                    while remaining > 0:
                        to_read = min(524288, remaining)
                        data = vf.read(to_read)
                        if not data:
                            break
                        remaining -= len(data)
                        yield data

            partial_resp = make_response(_generate_range(serve_path, start, chunk_len), 206)
            partial_resp.headers['Content-Type'] = mime_type
            partial_resp.headers['Accept-Ranges'] = 'bytes'
            partial_resp.headers['Content-Range'] = f'bytes {start}-{end}/{file_size}'
            partial_resp.headers['Content-Length'] = str(chunk_len)
            partial_resp.headers['X-Video-Quality'] = req_q
            return partial_resp

    resp = send_file(serve_path, mimetype=mime_type, conditional=True)
    resp.headers['Accept-Ranges'] = 'bytes'
    resp.headers['Content-Length'] = str(file_size)
    resp.headers['X-Video-Quality'] = req_q
    return resp


@app.route('/')
def home():
    return redirect(url_for('dashboard') if 'user_id' in session else url_for('auth'))


@app.route('/auth', methods=['GET', 'POST'])
def auth():
    if 'user_id' in session:
        session.permanent = True
        return redirect(url_for('dashboard'))
    error = request.args.get('error')
    success = None

    if request.method == 'POST':
        action = request.form.get('action')
        username = request.form.get('username', '').strip().lower()
        password = request.form.get('password', '').strip()
        fp = _compute_device_fingerprint()
        conn = get_db()

        try:
            if action == 'register':
                full_name = request.form.get('full_name', '').strip()
                if _is_device_blocked(conn, fp):
                    error = "Ye Phone/Device permanently BLOCKED hai! Policy violation ke karan is phone se naya account nahi ban sakta."
                elif not username or not password or not full_name:
                    error = "Saari details bharna zaroori hai."
                elif _contains_abusive_or_sexual_content(username) or _contains_abusive_or_sexual_content(full_name):
                    error = "Username ya Name mein abusive/inappropriate shabd allowed nahi hain."
                elif conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone():
                    error = f"Username '@{username}' pehle se registered hai! Dusra username chunein."
                else:
                    conn.execute(
                        "INSERT INTO users (username, full_name, password, last_device_fp) VALUES (?, ?, ?, ?)",
                        (username, full_name, generate_password_hash(password), fp)
                    )
                    conn.commit()
                    success = "Account ban gaya! Ab login karein."

            elif action == 'login':
                user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
                if not user or not check_password_hash(user['password'], password):
                    error = "Galat Username ya Password!"
                elif user['is_blocked'] == 1:
                    error = "Aapka account permanently BLOCK hai! Sirf Admin hi unblock kar sakta hai."
                elif user['is_admin'] != 1 and _is_device_blocked(conn, fp):
                    error = "Ye Phone/Device permanently BLOCK hai! Is device se login allowed nahi hai."
                else:
                    session.permanent = True
                    session['user_id'] = user['id']
                    session['username'] = user['username']
                    session['is_admin'] = user['is_admin']
                    conn.execute(
                        "UPDATE users SET last_seen = ?, last_device_fp = ? WHERE id = ?",
                        (datetime.now(timezone.utc).isoformat(), fp, user['id'])
                    )
                    conn.commit()
                    conn.close()
                    return redirect(url_for('admin_panel' if user['is_admin'] else 'dashboard'))
        finally:
            try:
                conn.close()
            except Exception:
                pass

    return render_template('auth.html', error=error, success=success, logo_url=_get_site_logo_url())


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('auth'))


@app.route('/dashboard')
@login_required
def dashboard():
    shared_lecture_id = 0
    try:
        shared_lecture_id = int(request.args.get('lecture', 0) or 0)
    except (TypeError, ValueError):
        shared_lecture_id = 0

    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (session['user_id'],)).fetchone()
    has_access, remaining_seconds = _sync_user_unlock_expiry(conn, user)
    user = conn.execute("SELECT * FROM users WHERE id = ?", (session['user_id'],)).fetchone()
    courses = conn.execute("SELECT * FROM courses ORDER BY id DESC").fetchall()
    settings = conn.execute("SELECT screenshot_blocker FROM site_settings WHERE id = 1").fetchone()
    conn.close()
    ss_blocked = bool(settings and settings['screenshot_blocker'] == 1 and user['is_admin'] != 1)
    return render_template(
        'dashboard.html',
        user=user,
        courses=courses,
        ss_blocked=ss_blocked,
        logo_url=_get_site_logo_url(),
        remaining_seconds=remaining_seconds,
        has_full_access=has_access,
        shared_lecture_id=shared_lecture_id
    )


@app.route('/api/heartbeat', methods=['POST'])
@login_required
def heartbeat():
    session.permanent = True
    uid = session['user_id']

    def _do_hb():
        conn = get_db()
        try:
            user = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
            if user and user['is_blocked'] == 1:
                return {'blocked': True}
            has_access, remaining_seconds = _sync_user_unlock_expiry(conn, user)
            conn.execute(
                "UPDATE users SET last_seen = ? WHERE id = ?",
                (datetime.now(timezone.utc).isoformat(), uid)
            )
            settings = conn.execute("SELECT screenshot_blocker FROM site_settings WHERE id = 1").fetchone()
            conn.commit()
            return {
                'blocked': False,
                'ss_blocked': bool(settings and settings['screenshot_blocker'] == 1),
                'is_unlocked': has_access,
                'remaining_seconds': remaining_seconds
            }
        finally:
            conn.close()

    try:
        res_data = _run_db_write_with_retry(_do_hb, max_retries=5)
    except sqlite3.OperationalError:
        return jsonify({'status': 'busy', 'retry': True}), 200

    if res_data.get('blocked'):
        session.clear()
        return jsonify({'status': 'blocked'}), 403

    _auto_purge_stale_cache_and_storage(force=False)
    return jsonify({
        'status': 'online',
        'ss_blocked': res_data['ss_blocked'],
        'is_unlocked': res_data['is_unlocked'],
        'remaining_seconds': res_data['remaining_seconds']
    })


@app.route('/api/live_stream')
@login_required
def get_live_stream():
    req_course_id = request.args.get('course_id', '').strip()
    target_cid = int(req_course_id) if req_course_id.isdigit() and int(req_course_id) > 0 else None

    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (session['user_id'],)).fetchone()
    has_access, _ = _sync_user_unlock_expiry(conn, user)
    row = conn.execute(
        "SELECT live_stream_url, live_stream_title, live_stream_banner, live_course_id FROM site_settings WHERE id = 1"
    ).fetchone()
    courses_live_rows = conn.execute(
        "SELECT id, title, banner_path, live_url, live_title, live_banner FROM courses WHERE live_url IS NOT NULL AND TRIM(live_url) != '' ORDER BY id DESC"
    ).fetchall()
    conn.close()

    raw_url = (row['live_stream_url'] if row and 'live_stream_url' in row.keys() else '') or ''
    live_title = ((row['live_stream_title'] if row and 'live_stream_title' in row.keys() else '') or 'LIVE CLASS STREAM').strip()
    live_banner = ((row['live_stream_banner'] if row and 'live_stream_banner' in row.keys() else '') or '').strip()
    global_target_cid = row['live_course_id'] if (row and 'live_course_id' in row.keys() and row['live_course_id']) else None

    all_lives = []
    main_parsed = _parse_live_stream_url(raw_url)
    if main_parsed['is_live']:
        all_lives.append({
            'id': 'main',
            'course_id': global_target_cid,
            'course_title': 'Main Dashboard Live' if not global_target_cid else 'Special Portal Live',
            'live_title': live_title or 'LIVE CLASS STREAM',
            'live_banner': live_banner,
            'raw_url': main_parsed['raw_url'],
            'embed_url': main_parsed['embed_url'] if has_access else '',
            'open_url': main_parsed.get('open_url', main_parsed['raw_url']) if has_access else '',
            'youtube_id': main_parsed.get('youtube_id', ''),
            'provider': main_parsed.get('provider', ''),
            'is_direct_video': main_parsed['is_direct_video'],
            'is_hls': main_parsed['is_hls'],
            'locked': not has_access,
            'is_main': True
        })

    for cr in courses_live_rows:
        cp = _parse_live_stream_url(cr['live_url'])
        if cp['is_live']:
            all_lives.append({
                'id': f"course_{cr['id']}",
                'course_id': cr['id'],
                'course_title': cr['title'],
                'live_title': (cr['live_title'] or '').strip() or f"{cr['title']} — LIVE",
                'live_banner': (cr['live_banner'] or '').strip() or (cr['banner_path'] or ''),
                'raw_url': cp['raw_url'],
                'embed_url': cp['embed_url'] if has_access else '',
                'open_url': cp.get('open_url', cp['raw_url']) if has_access else '',
                'youtube_id': cp.get('youtube_id', ''),
                'provider': cp.get('provider', ''),
                'is_direct_video': cp['is_direct_video'],
                'is_hls': cp['is_hls'],
                'locked': not has_access,
                'is_main': False
            })

    selected_live = None
    if target_cid is not None:
        selected_live = next((x for x in all_lives if x['course_id'] == target_cid), None)
    else:
        if main_parsed['is_live']:
            selected_live = all_lives[0]
        elif all_lives:
            selected_live = all_lives[0]

    if selected_live:
        resp = dict(selected_live)
        resp['is_live'] = True
    else:
        resp = {
            'is_live': False,
            'raw_url': '',
            'embed_url': '',
            'open_url': '',
            'youtube_id': '',
            'provider': '',
            'is_direct_video': False,
            'is_hls': False,
            'live_title': live_title or 'LIVE CLASS STREAM',
            'live_banner': live_banner,
            'course_id': global_target_cid,
            'locked': not has_access
        }

    resp['main_raw_url'] = raw_url
    resp['main_live_title'] = live_title or 'LIVE CLASS STREAM'
    resp['main_live_banner'] = live_banner
    resp['main_course_id'] = global_target_cid
    resp['all_lives'] = all_lives
    resp['total_live_count'] = len(all_lives)
    return jsonify(resp)


@app.route('/api/admin/set_live_stream', methods=['POST'])
@login_required
@admin_required
def admin_set_live_stream():
    conn = get_db()
    curr = conn.execute(
        "SELECT live_stream_url, live_stream_title, live_stream_banner, live_course_id FROM site_settings WHERE id = 1"
    ).fetchone()
    curr_banner = (curr['live_stream_banner'] if curr and 'live_stream_banner' in curr.keys() else '') or ''

    remove_banner = False
    if request.content_type and 'multipart/form-data' in request.content_type:
        raw_url = (request.form.get('live_stream_url') or '').strip()
        live_title = (request.form.get('live_stream_title') or '').strip() or 'LIVE CLASS STREAM'
        raw_cid = (request.form.get('live_course_id') or '').strip()
        target_cid = int(raw_cid) if raw_cid.isdigit() and int(raw_cid) > 0 else None
        remove_banner = (request.form.get('remove_banner') or '').strip() == '1'
        banner_file = request.files.get('live_banner')

        banner_url = '' if remove_banner else curr_banner
        if remove_banner and curr_banner:
            _remove_upload_file(curr_banner)

        if banner_file and banner_file.filename:
            safe_name = secure_filename(banner_file.filename) or 'live_banner.png'
            filename = f"live_{int(datetime.now(timezone.utc).timestamp())}_{safe_name}"
            banner_file.save(os.path.join(app.config['UPLOAD_FOLDER'], 'banners', filename))
            if curr_banner:
                _remove_upload_file(curr_banner)
            banner_url = f"/static/uploads/banners/{filename}"
    else:
        data = request.get_json(silent=True) or {}
        raw_url = (data.get('live_stream_url') or '').strip()
        live_title = (data.get('live_stream_title') or '').strip() or 'LIVE CLASS STREAM'
        raw_cid = str(data.get('live_course_id') or '').strip()
        target_cid = int(raw_cid) if raw_cid.isdigit() and int(raw_cid) > 0 else None
        remove_banner = bool(data.get('remove_banner'))
        banner_url = '' if remove_banner else curr_banner
        if remove_banner and curr_banner:
            _remove_upload_file(curr_banner)

    target_course_name = ''
    if target_cid:
        c_row = conn.execute("SELECT id, title, live_banner FROM courses WHERE id = ?", (target_cid,)).fetchone()
        if c_row:
            target_course_name = c_row['title']
            c_banner = banner_url or (c_row['live_banner'] or '')
            if remove_banner:
                c_banner = ''
            conn.execute(
                "UPDATE courses SET live_url = ?, live_title = ?, live_banner = ? WHERE id = ?",
                (raw_url, live_title if raw_url else '', c_banner if raw_url else '', target_cid)
            )
            conn.execute(
                "UPDATE site_settings SET live_stream_url = '', live_stream_title = ?, live_stream_banner = '', live_course_id = ? WHERE id = 1",
                (live_title, target_cid)
            )
        else:
            target_cid = None

    if not target_cid:
        conn.execute(
            "UPDATE site_settings SET live_stream_url = ?, live_stream_title = ?, live_stream_banner = ?, live_course_id = NULL WHERE id = 1",
            (raw_url, live_title, banner_url)
        )

    if raw_url:
        scope_label = f" ({target_course_name} Portal)" if target_course_name else " (Main Dashboard Live)"
        conn.execute(
            "INSERT INTO notifications (title, message, course_id, created_ts, dismissed_by_users) VALUES (?, ?, ?, ?, '[]')",
            (f"🔴 LIVE{scope_label}: {live_title}", "Live class abhi chal rahi hai! Dashboard Live Portal par click karke join karein.", target_cid, time.time())
        )
    conn.commit()
    conn.close()

    parsed = _parse_live_stream_url(raw_url)
    parsed['live_title'] = live_title
    parsed['live_banner'] = banner_url
    parsed['live_course_id'] = target_cid
    parsed['success'] = True
    if raw_url:
        if target_course_name:
            parsed['message'] = f"Live stream '{live_title}' sirf '{target_course_name}' Portal aur Main Dashboard Live mein LIVE ho gayi hai!"
        else:
            parsed['message'] = f"Main Dashboard Live '{live_title}' LIVE ho gayi hai!"
    else:
        parsed['message'] = "Live stream band kar di gayi hai."
    return jsonify(parsed)


@app.route('/api/admin/stop_course_live/<int:course_id>', methods=['POST'])
@login_required
@admin_required
def admin_stop_course_live(course_id):
    conn = get_db()
    conn.execute("UPDATE courses SET live_url = '', live_title = '', live_banner = '' WHERE id = ?", (course_id,))
    conn.execute("UPDATE site_settings SET live_stream_url = '', live_course_id = NULL WHERE id = 1 AND live_course_id = ?", (course_id,))
    conn.commit()
    conn.close()
    return jsonify({'success': True, 'message': 'Portal ki live class off kar di gayi hai.'})


@app.route('/api/admin/edit_course/<int:course_id>', methods=['POST'])
@login_required
@admin_required
def admin_edit_course(course_id):
    conn = get_db()
    course = conn.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
    if not course:
        conn.close()
        return jsonify({'success': False, 'message': 'Course nahi mila!'}), 404

    title = (request.form.get('title') or '').strip() or course['title']
    description = (request.form.get('description') or '').strip() or (course['description'] or '')
    tag = (request.form.get('tag') or '').strip() or (course['tag'] or 'New')
    validity = (request.form.get('validity') or '').strip() or (course['validity'] or '30 Mar 2027')
    banner_file = request.files.get('banner')

    banner_url = course['banner_path']
    if banner_file and banner_file.filename:
        safe_name = secure_filename(banner_file.filename) or 'banner.png'
        filename = f"{int(datetime.now(timezone.utc).timestamp())}_{safe_name}"
        banner_file.save(os.path.join(app.config['UPLOAD_FOLDER'], 'banners', filename))
        _remove_upload_file(course['banner_path'])
        banner_url = f"/static/uploads/banners/{filename}"

    conn.execute(
        "UPDATE courses SET title = ?, description = ?, tag = ?, validity = ?, banner_path = ? WHERE id = ?",
        (title, description, tag, validity, banner_url, course_id)
    )
    conn.commit()
    conn.close()
    return jsonify({'success': True, 'message': f"Course '{title}' aur banner update ho gaya!"})


@app.route('/api/notifications')
@login_required
def get_notifications():
    uid = int(session['user_id'])
    is_admin = int(session.get('is_admin') or 0) == 1
    conn = get_db()
    _purge_expired_notifications(conn)
    conn.commit()
    rows = conn.execute("""
        SELECT n.*, c.title as course_title, s.name as subject_name, m.title as material_title
        FROM notifications n
        LEFT JOIN courses c ON n.course_id = c.id
        LEFT JOIN subjects s ON n.subject_id = s.id
        LEFT JOIN materials m ON n.material_id = m.id
        ORDER BY n.id DESC LIMIT 40
    """).fetchall()
    conn.close()

    now_ts = time.time()
    out = []
    for r in rows:
        d = dict(r)
        try:
            dismissed_list = _json.loads(d.get('dismissed_by_users') or '[]')
        except Exception:
            dismissed_list = []
        if not is_admin and uid in dismissed_list:
            continue
        c_ts = d.get('created_ts')
        if c_ts is None:
            c_ts = now_ts
        rem_sec = max(0, int(float(c_ts) + NOTIFICATION_TTL_SECONDS - now_ts))
        d['remaining_24h_seconds'] = rem_sec
        d['can_delete'] = True
        out.append(d)
    return jsonify(out[:25])


@app.route('/api/notifications/<int:notif_id>/delete', methods=['POST'])
@app.route('/api/notifications/delete/<int:notif_id>', methods=['POST'])
@login_required
def delete_notification_item(notif_id):
    uid = int(session['user_id'])
    is_admin = int(session.get('is_admin') or 0) == 1
    conn = get_db()
    _ensure_notifications_schema(conn)
    row = conn.execute("SELECT id, dismissed_by_users FROM notifications WHERE id = ?", (notif_id,)).fetchone()
    if not row:
        conn.close()
        return jsonify({'success': False, 'message': 'Notification nahi mila'}), 404

    if is_admin:
        conn.execute("DELETE FROM notifications WHERE id = ?", (notif_id,))
    else:
        try:
            d_list = _json.loads(row['dismissed_by_users'] or '[]')
            if not isinstance(d_list, list):
                d_list = []
        except Exception:
            d_list = []
        if uid not in d_list:
            d_list.append(uid)
        conn.execute(
            "UPDATE notifications SET dismissed_by_users = ? WHERE id = ?",
            (_json.dumps(d_list), notif_id)
        )
    conn.commit()
    conn.close()
    return jsonify({'success': True})


@app.route('/api/notifications/clear', methods=['POST'])
@login_required
def clear_all_notifications():
    uid = int(session['user_id'])
    is_admin = int(session.get('is_admin') or 0) == 1
    conn = get_db()
    _purge_expired_notifications(conn)
    if is_admin:
        conn.execute("DELETE FROM notifications")
    else:
        rows = conn.execute("SELECT id, dismissed_by_users FROM notifications").fetchall()
        for r in rows:
            try:
                d_list = _json.loads(r['dismissed_by_users'] or '[]')
                if not isinstance(d_list, list):
                    d_list = []
            except Exception:
                d_list = []
            if uid not in d_list:
                d_list.append(uid)
            conn.execute(
                "UPDATE notifications SET dismissed_by_users = ? WHERE id = ?",
                (_json.dumps(d_list), r['id'])
            )
    conn.commit()
    conn.close()
    return jsonify({'success': True})


@app.route('/api/profile/update', methods=['POST'])
@login_required
def update_profile():
    full_name = request.form.get('full_name', '').strip()
    new_password = request.form.get('new_password', '').strip()
    avatar = request.files.get('avatar')

    if full_name and _contains_abusive_or_sexual_content(full_name):
        return jsonify({'success': False, 'message': 'Name mein abusive shabd allowed nahi hain.'}), 400

    conn = get_db()
    if full_name:
        conn.execute("UPDATE users SET full_name = ? WHERE id = ?", (full_name, session['user_id']))
    if new_password:
        conn.execute("UPDATE users SET password = ? WHERE id = ?", (generate_password_hash(new_password), session['user_id']))
    if avatar and avatar.filename:
        safe = secure_filename(avatar.filename) or 'avatar.png'
        fname = f"user_{session['user_id']}_{int(datetime.now(timezone.utc).timestamp())}_{safe}"
        avatar.save(os.path.join(app.config['UPLOAD_FOLDER'], 'avatars', fname))
        avatar_url = f"/static/uploads/avatars/{fname}"
        conn.execute("UPDATE users SET avatar_path = ? WHERE id = ?", (avatar_url, session['user_id']))

    user = conn.execute("SELECT full_name, username, avatar_path FROM users WHERE id = ?", (session['user_id'],)).fetchone()
    conn.commit()
    conn.close()
    return jsonify({
        'success': True,
        'message': 'Profile & Photo update ho gayi!',
        'full_name': user['full_name'],
        'avatar_path': user['avatar_path']
    })


@app.route('/api/course/<int:course_id>/subjects')
@login_required
def get_subjects(course_id):
    conn = get_db()
    cur = conn.cursor()
    _migrate_flat_sst_and_science_to_grouped(cur)
    _repair_orphan_materials_and_chapters(cur)
    conn.commit()
    subjects = cur.execute("""
        SELECT s.*,
               (SELECT COUNT(*) FROM chapters ch WHERE ch.subject_id = s.id) as chapter_count,
               (SELECT COUNT(*) FROM materials m WHERE m.subject_id = s.id) as item_count
        FROM subjects s WHERE s.course_id = ? ORDER BY s.id ASC
    """, (course_id,)).fetchall()
    conn.close()
    return jsonify([dict(s) for s in subjects])


@app.route('/api/course/<int:course_id>/recent_materials')
@login_required
def get_course_recent_materials(course_id):
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (session['user_id'],)).fetchone()
    has_access, _ = _sync_user_unlock_expiry(conn, user)
    course = conn.execute("SELECT banner_path FROM courses WHERE id = ?", (course_id,)).fetchone()
    fallback_thumb = course['banner_path'] if course and course['banner_path'] else ''
    rows = conn.execute("""
        SELECT m.*, s.name as subject_name, s.parent_subject as parent_subject, ch.name as chapter_name
        FROM materials m
        JOIN subjects s ON m.subject_id = s.id
        LEFT JOIN chapters ch ON m.chapter_id = ch.id
        WHERE s.course_id = ?
        ORDER BY m.id DESC LIMIT 40
    """, (course_id,)).fetchall()
    conn.close()
    out = []
    for idx, m in enumerate(rows, 1):
        item = _build_material_payload(m, has_access, index=idx, fallback_thumb=fallback_thumb)
        parent_lbl = (m['parent_subject'] or '').strip()
        item['subject_name'] = f"{parent_lbl} • {m['subject_name']}" if parent_lbl else m['subject_name']
        item['chapter_name'] = m['chapter_name'] or 'Chapter 1'
        out.append(item)
    return jsonify(out)


@app.route('/api/course/<int:course_id>/pdfs')
@login_required
def get_course_pdfs_and_dpps(course_id):
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (session['user_id'],)).fetchone()
    has_access, _ = _sync_user_unlock_expiry(conn, user)
    course = conn.execute("SELECT banner_path FROM courses WHERE id = ?", (course_id,)).fetchone()
    fallback_thumb = course['banner_path'] if course and course['banner_path'] else ''
    rows = conn.execute("""
        SELECT m.*, s.name as subject_name, s.parent_subject as parent_subject, ch.name as chapter_name
        FROM materials m
        JOIN subjects s ON m.subject_id = s.id
        LEFT JOIN chapters ch ON m.chapter_id = ch.id
        WHERE s.course_id = ?
          AND (
              (m.pdf_path IS NOT NULL AND TRIM(m.pdf_path) != '')
              OR LOWER(TRIM(COALESCE(m.material_type, 'lecture'))) IN ('dpp', 'pdf')
          )
        ORDER BY m.id DESC
    """, (course_id,)).fetchall()
    conn.close()
    out = []
    for idx, m in enumerate(rows, 1):
        item = _build_material_payload(m, has_access, index=idx, fallback_thumb=fallback_thumb)
        parent_lbl = (m['parent_subject'] or '').strip()
        item['subject_name'] = f"{parent_lbl} • {m['subject_name']}" if parent_lbl else m['subject_name']
        item['chapter_name'] = m['chapter_name'] or 'Chapter 1'
        out.append(item)
    return jsonify(out)


@app.route('/api/subject/<int:subject_id>/chapters')
@login_required
def get_chapters(subject_id):
    conn = get_db()
    cur = conn.cursor()
    _repair_orphan_materials_and_chapters(cur)
    conn.commit()
    chapters = cur.execute("""
        SELECT ch.*,
               (SELECT COUNT(*) FROM materials m WHERE m.chapter_id = ch.id) as lecture_count
        FROM chapters ch WHERE ch.subject_id = ? ORDER BY ch.id ASC
    """, (subject_id,)).fetchall()
    conn.close()
    return jsonify([dict(ch) for ch in chapters])


def _build_material_payload(m, has_access, my_rxn='', index=None, fallback_thumb='', comment_count=0):
    raw_video = (m['video_path'] or '').strip()
    raw_pdf = (m['pdf_path'] or '').strip()
    raw_thumb = (m['thumb_path'] if 'thumb_path' in m.keys() else '') or ''
    mat_type = ((m['material_type'] if 'material_type' in m.keys() else '') or 'lecture').strip().lower()
    if mat_type not in ('lecture', 'dpp', 'pdf'):
        mat_type = 'lecture'

    is_ext_video = _is_external_url(raw_video)
    is_ext_pdf = _is_external_url(raw_pdf)

    ext_v_info = _parse_external_media_url(raw_video, media_kind='video') if is_ext_video else {}
    ext_p_info = _parse_external_media_url(raw_pdf, media_kind='pdf') if is_ext_pdf else {}

    v_fname, v_disk = ('', '') if is_ext_video else _resolve_media_disk_path(raw_video, 'videos')
    p_fname, p_disk = ('', '') if is_ext_pdf else _resolve_media_disk_path(raw_pdf, 'pdfs')
    t_fname, t_disk = ('', '') if _is_external_url(raw_thumb) else _resolve_media_disk_path(raw_thumb, 'thumbnails')

    has_video_file = bool(is_ext_video or (v_fname and v_disk and os.path.isfile(v_disk) and os.path.getsize(v_disk) > 0))
    has_pdf_file = bool(is_ext_pdf or (p_fname and p_disk and os.path.isfile(p_disk) and os.path.getsize(p_disk) > 0))
    has_thumb_file = bool(_is_external_url(raw_thumb) or (t_fname and t_disk and os.path.isfile(t_disk) and os.path.getsize(t_disk) > 0))

    if has_access and has_video_file:
        video_url = ext_v_info['embed_url'] if is_ext_video else f"/stream/video/{v_fname}"
    else:
        video_url = None

    if has_access and has_pdf_file:
        pdf_url = ext_p_info['open_url'] if is_ext_pdf else f"/static/uploads/pdfs/{p_fname}"
        pdf_embed_url = ext_p_info['embed_url'] if is_ext_pdf else f"/static/uploads/pdfs/{p_fname}"
    else:
        pdf_url = None
        pdf_embed_url = None

    yt_id = ext_v_info.get('youtube_id', '') if is_ext_video else ''
    if fallback_thumb:
        thumb_url = fallback_thumb
    elif _is_external_url(raw_thumb):
        thumb_url = raw_thumb
    elif has_thumb_file:
        thumb_url = f"/static/uploads/thumbnails/{t_fname}"
    elif yt_id:
        thumb_url = f"https://i.ytimg.com/vi/{yt_id}/hqdefault.jpg"
    else:
        thumb_url = '/static/images/elite_logo.jpg'

    stored_dur = (m['duration'] or '').strip()
    if not stored_dur or stored_dur.lower() in ('ultra uhd', '3h 45m • ultra uhd', '3h 30m • 240p–720p hd'):
        detected_dur = _detect_video_duration_from_disk(v_disk) if (has_video_file and not is_ext_video) else ''
        if mat_type == 'dpp':
            display_dur = detected_dur or 'DPP Sheet'
        elif mat_type == 'pdf' or (has_pdf_file and not has_video_file):
            display_dur = detected_dur or 'PDF Notes'
        else:
            display_dur = detected_dur or ('YT HD Stream' if yt_id else ('HD Stream Link' if is_ext_video else 'Video Lecture'))
    else:
        display_dur = stored_dur

    if not has_access:
        status_msg = "Lecture/DPP/PDF unlock karne ke liye 30h Access Key dalein."
    elif (raw_video and not has_video_file) or (raw_pdf and not has_pdf_file):
        status_msg = "Uploaded file server par nahi mili; Link Attachment se add karne par kabhi expire nahi hogi."
    elif not has_video_file and not has_pdf_file:
        status_msg = "Published (Video/PDF link ya file attached nahi hai)."
    else:
        status_msg = "Ready"

    payload = {
        'id': m['id'],
        'subject_id': m['subject_id'],
        'chapter_id': m['chapter_id'],
        'title': m['title'],
        'material_type': mat_type,
        'duration': display_dur,
        'views': m['views'] or 0,
        'likes': m['likes'] or 0,
        'dislikes': m['dislikes'] or 0,
        'comment_count': comment_count,
        'my_reaction': my_rxn,
        'liked_by_me': (my_rxn == 'like'),
        'locked': not has_access,
        'has_video': has_video_file,
        'is_external_video': is_ext_video,
        'video_provider': ext_v_info.get('provider', 'local') if is_ext_video else 'local',
        'youtube_id': yt_id if has_access else '',
        'is_direct_video': bool(ext_v_info.get('is_direct_video', True)) if is_ext_video else True,
        'video_raw_url': ext_v_info.get('open_url', '') if (has_access and is_ext_video) else '',
        'has_pdf': has_pdf_file,
        'is_external_pdf': is_ext_pdf,
        'video_url': video_url,
        'video_ext': os.path.splitext(v_fname)[1].lower() if v_fname else '',
        'pdf_url': pdf_url,
        'pdf_embed_url': pdf_embed_url,
        'thumb_url': thumb_url,
        'course_banner': fallback_thumb or thumb_url,
        'share_path': f"/dashboard?lecture={m['id']}",
        'status_message': status_msg
    }
    if index is not None:
        payload['index'] = index
    return payload


@app.route('/api/material/<int:material_id>')
@login_required
def get_single_material(material_id):
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (session['user_id'],)).fetchone()
    has_access, _ = _sync_user_unlock_expiry(conn, user)
    m = conn.execute("""
        SELECT m.*, c.banner_path as course_banner
        FROM materials m
        LEFT JOIN subjects s ON m.subject_id = s.id
        LEFT JOIN courses c ON s.course_id = c.id
        WHERE m.id = ?
    """, (material_id,)).fetchone()
    if not m:
        conn.close()
        return jsonify({'success': False, 'message': 'Lecture nahi mila!'}), 404
    rxn_row = conn.execute(
        "SELECT reaction FROM user_reactions WHERE material_id = ? AND user_id = ?",
        (material_id, session['user_id'])
    ).fetchone()
    cmt_cnt = conn.execute("SELECT COUNT(*) FROM comments WHERE material_id = ?", (material_id,)).fetchone()[0]
    conn.close()
    my_rxn = rxn_row['reaction'] if rxn_row else ''
    item = _build_material_payload(
        m,
        has_access,
        my_rxn=my_rxn,
        fallback_thumb=m['course_banner'] or '',
        comment_count=cmt_cnt
    )
    item['success'] = True
    return jsonify(item)


@app.route('/api/chapter/<int:chapter_id>/materials')
@login_required
def get_chapter_materials(chapter_id):
    conn = get_db()
    cur = conn.cursor()
    materials = _fetch_materials_for_chapter_smart(cur, chapter_id)
    user = cur.execute("SELECT * FROM users WHERE id = ?", (session['user_id'],)).fetchone()
    has_access, _ = _sync_user_unlock_expiry(conn, user)

    ch_meta = cur.execute("""
        SELECT c.banner_path
        FROM chapters ch
        JOIN subjects s ON ch.subject_id = s.id
        JOIN courses c ON s.course_id = c.id
        WHERE ch.id = ?
    """, (chapter_id,)).fetchone()
    fallback_thumb = ch_meta['banner_path'] if ch_meta and ch_meta['banner_path'] else ''

    reactions = {
        row['material_id']: row['reaction']
        for row in cur.execute(
            "SELECT material_id, reaction FROM user_reactions WHERE user_id = ?",
            (session['user_id'],)
        ).fetchall()
    }
    comment_counts = {
        row['material_id']: row['cnt']
        for row in cur.execute(
            "SELECT material_id, COUNT(*) as cnt FROM comments GROUP BY material_id"
        ).fetchall()
    }
    conn.commit()
    conn.close()

    result = [
        _build_material_payload(
            m,
            has_access,
            my_rxn=reactions.get(m['id'], ''),
            index=idx,
            fallback_thumb=fallback_thumb,
            comment_count=comment_counts.get(m['id'], 0)
        )
        for idx, m in enumerate(materials, 1)
    ]
    return jsonify({'is_unlocked': has_access, 'materials': result})


@app.route('/api/material/<int:material_id>/view', methods=['POST'])
@login_required
def increment_view(material_id):
    conn = get_db()
    conn.execute("UPDATE materials SET views = COALESCE(views, 0) + 1 WHERE id = ?", (material_id,))
    row = conn.execute("SELECT views FROM materials WHERE id = ?", (material_id,)).fetchone()
    conn.commit()
    conn.close()
    return jsonify({'views': row['views'] if row else 0})


@app.route('/api/material/<int:material_id>/like', methods=['POST'])
@login_required
def like_material_compat(material_id):
    conn = get_db()
    existing = conn.execute(
        "SELECT id, reaction FROM user_reactions WHERE material_id = ? AND user_id = ?",
        (material_id, session['user_id'])
    ).fetchone()
    if existing and existing['reaction'] == 'like':
        conn.execute("DELETE FROM user_reactions WHERE id = ?", (existing['id'],))
        conn.execute("UPDATE materials SET likes = MAX(0, likes - 1) WHERE id = ?", (material_id,))
        liked = False
    else:
        if existing:
            conn.execute("UPDATE user_reactions SET reaction = 'like' WHERE id = ?", (existing['id'],))
            conn.execute("UPDATE materials SET dislikes = MAX(0, dislikes - 1) WHERE id = ?", (material_id,))
        else:
            conn.execute(
                "INSERT INTO user_reactions (material_id, user_id, reaction) VALUES (?, ?, 'like')",
                (material_id, session['user_id'])
            )
        conn.execute("UPDATE materials SET likes = likes + 1 WHERE id = ?", (material_id,))
        liked = True

    row = conn.execute("SELECT likes, dislikes FROM materials WHERE id = ?", (material_id,)).fetchone()
    conn.commit()
    conn.close()
    return jsonify({
        'likes': row['likes'] if row else 0,
        'dislikes': row['dislikes'] if row else 0,
        'liked': liked,
        'my_reaction': 'like' if liked else ''
    })


@app.route('/api/material/<int:material_id>/comments', methods=['GET', 'POST'])
@login_required
def material_comments(material_id):
    conn = get_db()
    if request.method == 'POST':
        data = request.get_json() or {}
        content = data.get('content', '').strip()
        if content and _contains_abusive_or_sexual_content(content):
            conn.close()
            return jsonify({'success': False, 'message': 'Comment mein abusive ya sexual language strictly prohibited hai.'}), 400
        parent_id = data.get('parent_id')
        if parent_id is not None and parent_id != '':
            try:
                parent_id = int(parent_id)
                parent_exists = conn.execute(
                    "SELECT id FROM comments WHERE id = ? AND material_id = ?",
                    (parent_id, material_id)
                ).fetchone()
                if not parent_exists:
                    parent_id = None
            except (TypeError, ValueError):
                parent_id = None
        else:
            parent_id = None

        if content:
            conn.execute(
                "INSERT INTO comments (material_id, user_id, username, parent_id, content) VALUES (?, ?, ?, ?, ?)",
                (material_id, session['user_id'], session['username'], parent_id, content[:1200])
            )
            conn.commit()

    rows = conn.execute("""
        SELECT c.*, u.avatar_path, u.full_name, u.is_admin,
               (SELECT COUNT(*) FROM comment_likes cl WHERE cl.comment_id = c.id) as like_count,
               EXISTS(SELECT 1 FROM comment_likes cl WHERE cl.comment_id = c.id AND cl.user_id = ?) as liked_by_me
        FROM comments c
        LEFT JOIN users u ON c.user_id = u.id
        WHERE c.material_id = ? ORDER BY c.id ASC
    """, (session['user_id'], material_id)).fetchall()
    conn.close()

    top_comments = []
    replies_map = {}
    for r in rows:
        item = dict(r)
        item['can_delete'] = (r['user_id'] == session['user_id'] or session.get('is_admin') == 1)
        item['like_count'] = int(r['like_count'] or 0)
        item['liked_by_me'] = bool(r['liked_by_me'])
        if r['parent_id'] is None:
            item['replies'] = []
            top_comments.append(item)
            replies_map[r['id']] = item['replies']
        else:
            if r['parent_id'] in replies_map:
                replies_map[r['parent_id']].append(item)
            else:
                item['replies'] = []
                top_comments.append(item)
                replies_map[r['id']] = item['replies']
    return jsonify(top_comments)


@app.route('/api/comment/<int:comment_id>/like', methods=['POST'])
@login_required
def toggle_comment_like(comment_id):
    conn = get_db()
    cmt = conn.execute("SELECT id FROM comments WHERE id = ?", (comment_id,)).fetchone()
    if not cmt:
        conn.close()
        return jsonify({'success': False, 'message': 'Comment nahi mila'}), 404

    existing = conn.execute(
        "SELECT id FROM comment_likes WHERE comment_id = ? AND user_id = ?",
        (comment_id, session['user_id'])
    ).fetchone()
    if existing:
        conn.execute("DELETE FROM comment_likes WHERE id = ?", (existing['id'],))
        liked = False
    else:
        conn.execute(
            "INSERT INTO comment_likes (comment_id, user_id) VALUES (?, ?)",
            (comment_id, session['user_id'])
        )
        liked = True

    like_count = conn.execute(
        "SELECT COUNT(*) FROM comment_likes WHERE comment_id = ?",
        (comment_id,)
    ).fetchone()[0]
    conn.commit()
    conn.close()
    return jsonify({'success': True, 'liked': liked, 'like_count': int(like_count)})


@app.route('/api/comment/<int:comment_id>/delete', methods=['POST'])
@login_required
def delete_comment(comment_id):
    conn = get_db()
    row = conn.execute("SELECT id, user_id FROM comments WHERE id = ?", (comment_id,)).fetchone()
    if not row:
        conn.close()
        return jsonify({'success': False, 'message': 'Comment nahi mila'}), 404
    if row['user_id'] != session['user_id'] and session.get('is_admin') != 1:
        conn.close()
        return jsonify({'success': False, 'message': 'Permission denied'}), 403
    conn.execute("DELETE FROM comment_likes WHERE comment_id IN (SELECT id FROM comments WHERE id = ? OR parent_id = ?)", (comment_id, comment_id))
    conn.execute("DELETE FROM comments WHERE id = ? OR parent_id = ?", (comment_id, comment_id))
    conn.commit()
    conn.close()
    return jsonify({'success': True})


@app.route('/api/chat/peers')
@login_required
def chat_peers():
    conn = get_db()
    me_id = session['user_id']
    rows = conn.execute(
        """SELECT id, username, full_name, is_admin, avatar_path, last_seen
           FROM users
           WHERE id != ? AND is_blocked = 0
           ORDER BY is_admin DESC, last_seen DESC LIMIT 120""",
        (me_id,)
    ).fetchall()
    conn.close()
    now = datetime.now(timezone.utc)
    peers = []
    for r in rows:
        try:
            dt_last = datetime.fromisoformat(r['last_seen'])
            if dt_last.tzinfo is None:
                dt_last = dt_last.replace(tzinfo=timezone.utc)
            online = (now - dt_last).total_seconds() < 45
        except Exception:
            online = False
        peers.append({
            'id': r['id'],
            'username': r['username'],
            'full_name': r['full_name'],
            'is_admin': bool(r['is_admin']),
            'avatar_path': r['avatar_path'] or '',
            'is_online': online
        })
    return jsonify({'peers': peers})


@app.route('/api/chat/messages', methods=['GET', 'POST'])
@login_required
def chat_messages():
    conn = get_db()
    me_id = int(session['user_id'])
    is_admin = int(session.get('is_admin') or 0) == 1
    fp = _compute_device_fingerprint()

    _enforce_chat_zero_cache_limits(conn, force=False)

    if request.method == 'POST':
        data = request.get_json(silent=True) or {}
        room_type = (data.get('room_type') or 'public').strip().lower()
        content = (data.get('content') or '').strip()
        peer_id_raw = data.get('peer_id')

        if not content:
            conn.commit()
            conn.close()
            return jsonify({'success': False, 'message': 'Empty message'}), 400

        if not is_admin and _contains_abusive_or_sexual_content(content):
            u_row = conn.execute("SELECT chat_warnings FROM users WHERE id = ?", (me_id,)).fetchone()
            curr_warn = int((u_row['chat_warnings'] if u_row and u_row['chat_warnings'] is not None else 0)) + 1
            if curr_warn >= 3:
                _block_user_and_device_permanently(
                    conn,
                    me_id,
                    fp,
                    reason='3x Abusive/Sexual Content Violation in Live Chat'
                )
                conn.commit()
                conn.close()
                session.clear()
                return jsonify({
                    'success': False,
                    'blocked': True,
                    'warnings': 3,
                    'message': '🚫 3/3 Warnings Exceeded! Abusive/Sexual content ke karan aapka account aur phone permanently BLOCK kar diya gaya hai. Sirf Admin hi unblock kar sakta hai.'
                }), 403
            else:
                conn.execute("UPDATE users SET chat_warnings = ?, last_device_fp = ? WHERE id = ?", (curr_warn, fp, me_id))
                conn.commit()
                conn.close()
                left_chances = 3 - curr_warn
                return jsonify({
                    'success': False,
                    'warning': True,
                    'warnings': curr_warn,
                    'message': f"⚠️ WARNING ({curr_warn}/3): Chat mein gaali, abuse ya sexual baatein karna mana hai! {left_chances} warning ke baad aapka account aur phone permanently BLOCK ho jayega."
                }), 400

        now_ts = time.time()
        if room_type == 'private':
            try:
                peer_id = int(peer_id_raw)
            except (TypeError, ValueError):
                conn.commit()
                conn.close()
                return jsonify({'success': False, 'message': 'Select a student or admin for private chat'}), 400
            if peer_id == me_id:
                conn.commit()
                conn.close()
                return jsonify({'success': False, 'message': 'Cannot message yourself'}), 400
            conn.execute(
                "INSERT INTO chat_messages (room_type, sender_id, recipient_id, content, created_ts) VALUES ('private', ?, ?, ?, ?)",
                (me_id, peer_id, content[:600], now_ts)
            )
        else:
            conn.execute(
                "INSERT INTO chat_messages (room_type, sender_id, recipient_id, content, created_ts) VALUES ('public', ?, NULL, ?, ?)",
                (me_id, content[:600], now_ts)
            )
        _enforce_chat_zero_cache_limits(conn, force=True)
        conn.commit()

    room_type = (request.args.get('room_type') or 'public').strip().lower()
    since_id_raw = request.args.get('since_id', '0')
    try:
        since_id = max(0, int(since_id_raw or 0))
    except (TypeError, ValueError):
        since_id = 0

    if request.method == 'POST':
        data = request.get_json(silent=True) or {}
        room_type = (data.get('room_type') or room_type).strip().lower()
        peer_id_arg = data.get('peer_id')
        since_id = 0
    else:
        peer_id_arg = request.args.get('peer_id')

    cutoff_ts = time.time() - CHAT_TTL_SECONDS

    if room_type == 'private':
        try:
            peer_id = int(peer_id_arg)
        except (TypeError, ValueError):
            conn.commit()
            conn.close()
            return jsonify({'success': True, 'messages': [], 'incremental': False})
        if since_id > 0:
            rows = conn.execute("""
                SELECT m.id, m.room_type, m.sender_id, m.recipient_id, m.content, m.created_at, m.created_ts,
                       u.username as sender_username, u.full_name as sender_name, u.is_admin as sender_is_admin, u.avatar_path as sender_avatar
                FROM chat_messages m
                JOIN users u ON m.sender_id = u.id
                WHERE m.room_type = 'private' AND m.id > ?
                  AND (m.created_ts IS NULL OR m.created_ts >= ?)
                  AND ((m.sender_id = ? AND m.recipient_id = ?) OR (m.sender_id = ? AND m.recipient_id = ?))
                ORDER BY m.id ASC LIMIT 60
            """, (since_id, cutoff_ts, me_id, peer_id, peer_id, me_id)).fetchall()
            ordered_rows = rows
        else:
            rows = conn.execute("""
                SELECT m.id, m.room_type, m.sender_id, m.recipient_id, m.content, m.created_at, m.created_ts,
                       u.username as sender_username, u.full_name as sender_name, u.is_admin as sender_is_admin, u.avatar_path as sender_avatar
                FROM chat_messages m
                JOIN users u ON m.sender_id = u.id
                WHERE m.room_type = 'private'
                  AND (m.created_ts IS NULL OR m.created_ts >= ?)
                  AND ((m.sender_id = ? AND m.recipient_id = ?) OR (m.sender_id = ? AND m.recipient_id = ?))
                ORDER BY m.id DESC LIMIT 75
            """, (cutoff_ts, me_id, peer_id, peer_id, me_id)).fetchall()
            ordered_rows = list(reversed(rows))
    else:
        if since_id > 0:
            rows = conn.execute("""
                SELECT m.id, m.room_type, m.sender_id, m.recipient_id, m.content, m.created_at, m.created_ts,
                       u.username as sender_username, u.full_name as sender_name, u.is_admin as sender_is_admin, u.avatar_path as sender_avatar
                FROM chat_messages m
                JOIN users u ON m.sender_id = u.id
                WHERE m.room_type = 'public' AND m.id > ?
                  AND (m.created_ts IS NULL OR m.created_ts >= ?)
                ORDER BY m.id ASC LIMIT 60
            """, (since_id, cutoff_ts)).fetchall()
            ordered_rows = rows
        else:
            rows = conn.execute("""
                SELECT m.id, m.room_type, m.sender_id, m.recipient_id, m.content, m.created_at, m.created_ts,
                       u.username as sender_username, u.full_name as sender_name, u.is_admin as sender_is_admin, u.avatar_path as sender_avatar
                FROM chat_messages m
                JOIN users u ON m.sender_id = u.id
                WHERE m.room_type = 'public'
                  AND (m.created_ts IS NULL OR m.created_ts >= ?)
                ORDER BY m.id DESC LIMIT 90
            """, (cutoff_ts,)).fetchall()
            ordered_rows = list(reversed(rows))

    conn.commit()
    conn.close()
    out = []
    for r in ordered_rows:
        is_mine = (int(r['sender_id']) == me_id)
        out.append({
            'id': r['id'],
            'room_type': r['room_type'],
            'sender_id': r['sender_id'],
            'sender_username': r['sender_username'],
            'sender_name': r['sender_name'],
            'sender_is_admin': bool(r['sender_is_admin']),
            'sender_avatar': r['sender_avatar'] or '',
            'content': r['content'],
            'created_at': r['created_at'],
            'is_mine': is_mine,
            'can_delete': bool(is_mine or is_admin)
        })
    resp = jsonify({'success': True, 'messages': out, 'incremental': since_id > 0})
    resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    return resp


@app.route('/api/chat/message/<int:msg_id>/delete', methods=['POST'])
@login_required
def delete_chat_message(msg_id):
    conn = get_db()
    me_id = int(session['user_id'])
    is_admin = int(session.get('is_admin') or 0) == 1
    row = conn.execute("SELECT id, sender_id FROM chat_messages WHERE id = ?", (msg_id,)).fetchone()
    if not row:
        conn.close()
        return jsonify({'success': False, 'message': 'Message nahi mila'}), 404
    if int(row['sender_id']) != me_id and not is_admin:
        conn.close()
        return jsonify({'success': False, 'message': 'Aap sirf apni chat delete kar sakte hain!'}), 403
    conn.execute("DELETE FROM chat_messages WHERE id = ?", (msg_id,))
    conn.commit()
    conn.close()
    return jsonify({'success': True})


@app.route('/api/unlock', methods=['POST'])
@login_required
def unlock_content():
    data = request.get_json() or {}
    key_code = _normalize_key_code(data.get('key_code', ''))
    if not key_code:
        return jsonify({'success': False, 'message': 'Kripya Key Code enter karein!'})

    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        user_row = conn.execute("SELECT * FROM users WHERE id = ?", (session['user_id'],)).fetchone()
        if not user_row:
            conn.rollback()
            return jsonify({'success': False, 'message': 'Account nahi mila.'})

        if conn.execute("SELECT COUNT(*) FROM access_keys").fetchone()[0] < 10000:
            seed_access_keys(conn.cursor(), count=10000)

        key_row = conn.execute(
            "SELECT * FROM access_keys WHERE UPPER(TRIM(key_code)) = ?",
            (key_code,)
        ).fetchone()

        if not key_row:
            conn.rollback()
            return jsonify({'success': False, 'message': f"Invalid Key Code: '{key_code}' database mein nahi mila."})

        if int(key_row['is_used'] or 0) == 1:
            conn.rollback()
            return jsonify({'success': False, 'message': 'Ye Key Code pehle hi use ho chuka hai! Sirf unused key se hi unlock hoga.'})

        now_ts = time.time()
        expires_at = now_ts + KEY_VALIDITY_SECONDS

        conn.execute(
            """UPDATE access_keys
               SET is_used = 1, used_by = ?, used_by_user_id = ?, used_at = ?, expires_at = ?
               WHERE id = ? AND is_used = 0""",
            (session['username'], session['user_id'], now_ts, expires_at, key_row['id'])
        )
        conn.execute(
            """UPDATE users
               SET is_unlocked = 1, unlock_expires_at = ?, active_key_code = ?
               WHERE id = ?""",
            (expires_at, key_code, session['user_id'])
        )
        conn.commit()
        return jsonify({
            'success': True,
            'remaining_seconds': KEY_VALIDITY_SECONDS,
            'key_code': key_code,
            'message': f"Unlock Successful! Key '{key_code}' aapke account (@{session['username']}) mein save ho gayi hai aur 30 Hours tak active rahegi!"
        })
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        return jsonify({'success': False, 'message': f'Unlock error: {str(e)}'}), 500
    finally:
        conn.close()


@app.route('/api/admin/storage_status')
@login_required
@admin_required
def admin_storage_status():
    _auto_purge_stale_cache_and_storage(force=False)
    total_bytes = 0
    for root, _, files in os.walk(BASE_DIR):
        for fn in files:
            fp = os.path.join(root, fn)
            try:
                total_bytes += os.path.getsize(fp)
            except OSError:
                pass
    conn = get_db()
    users_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    mats_count = conn.execute("SELECT COUNT(*) FROM materials").fetchone()[0]
    chat_count = conn.execute("SELECT COUNT(*) FROM chat_messages").fetchone()[0]
    conn.close()
    mb_used = round(total_bytes / (1024 * 1024), 2)
    return jsonify({
        'used_mb': mb_used,
        'limit_mb': 5120,
        'users_count': users_count,
        'materials_count': mats_count,
        'chat_count': chat_count
    })


@app.route('/api/admin/purge_cache', methods=['POST'])
@login_required
@admin_required
def admin_purge_cache():
    _auto_purge_stale_cache_and_storage(force=True)
    return jsonify({'success': True, 'message': 'All temp chunks, old chat cache, WAL & stale files cleared! Storage ultra-compressed.'})


@app.route('/admin')
@login_required
@admin_required
def admin_panel():
    _auto_purge_stale_cache_and_storage(force=False)
    conn = get_db()
    cur = conn.cursor()
    _migrate_flat_sst_and_science_to_grouped(cur)
    _repair_orphan_materials_and_chapters(cur)
    if cur.execute("SELECT COUNT(*) FROM access_keys").fetchone()[0] < 10000:
        seed_access_keys(cur, count=10000)
    elif not os.path.isfile(KEYS_TXT_PATH):
        _write_keys_txt_file(cur)
    conn.commit()

    user = cur.execute("SELECT * FROM users WHERE id = ?", (session['user_id'],)).fetchone()
    courses = cur.execute("SELECT * FROM courses ORDER BY id DESC").fetchall()
    subjects = cur.execute("""
        SELECT subjects.*, courses.title as course_title,
               (SELECT COUNT(*) FROM chapters ch WHERE ch.subject_id = subjects.id) as chapter_count,
               (SELECT COUNT(*) FROM materials m WHERE m.subject_id = subjects.id) as material_count
        FROM subjects JOIN courses ON subjects.course_id = courses.id
        ORDER BY courses.id DESC, subjects.id ASC
    """).fetchall()
    chapters = cur.execute("""
        SELECT chapters.*, subjects.name as subject_name, subjects.parent_subject as parent_subject, courses.title as course_title,
               (SELECT COUNT(*) FROM materials m WHERE m.chapter_id = chapters.id) as material_count
        FROM chapters
        JOIN subjects ON chapters.subject_id = subjects.id
        JOIN courses ON subjects.course_id = courses.id
        ORDER BY courses.id DESC, subjects.id ASC, chapters.id ASC
    """).fetchall()
    materials = cur.execute("""
        SELECT m.*, s.name as subject_name, s.parent_subject as parent_subject, ch.name as chapter_name, c.title as course_title
        FROM materials m
        JOIN subjects s ON m.subject_id = s.id
        LEFT JOIN chapters ch ON m.chapter_id = ch.id
        JOIN courses c ON s.course_id = c.id
        ORDER BY m.id DESC
    """).fetchall()
    keys_stats = cur.execute("SELECT COUNT(*) as total, COALESCE(SUM(is_used), 0) as used FROM access_keys").fetchone()
    sample_keys = cur.execute("SELECT key_code FROM access_keys WHERE is_used = 0 LIMIT 24").fetchall()
    settings = cur.execute("SELECT screenshot_blocker, live_stream_url, live_stream_title, live_stream_banner, live_course_id FROM site_settings WHERE id = 1").fetchone()
    conn.close()
    logo_url = _get_site_logo_url()
    return render_template(
        'admin.html',
        user=user,
        courses=courses,
        subjects=subjects,
        chapters=chapters,
        materials=materials,
        keys_stats=keys_stats,
        sample_keys=sample_keys,
        ss_enabled=bool(settings and settings['screenshot_blocker'] == 1),
        live_stream_url=(settings['live_stream_url'] if settings else '') or '',
        live_stream_title=(settings['live_stream_title'] if settings else 'LIVE CLASS STREAM') or 'LIVE CLASS STREAM',
        live_stream_banner=(settings['live_stream_banner'] if settings else '') or '',
        live_course_id=(settings['live_course_id'] if settings and 'live_course_id' in settings.keys() else None),
        logo_url=logo_url
    )


@app.route('/api/admin/generate_10000_keys', methods=['POST'])
@app.route('/api/admin/generate_3000_keys', methods=['POST'])
@login_required
@admin_required
def api_generate_10000_keys():
    conn = get_db()
    cur = conn.cursor()
    added = seed_access_keys(cur, count=10000)
    total = cur.execute("SELECT COUNT(*) FROM access_keys").fetchone()[0]
    conn.commit()
    conn.close()
    return jsonify({
        'success': True,
        'added': added,
        'total': total,
        'message': f'Total {total} unique single-use keys (30h validity) ready hain ({added} nayi add hui) aur 10000_access_keys.txt update ho gayi!'
    })


@app.route('/api/admin/download_keys_txt')
@login_required
@admin_required
def api_download_keys_txt():
    conn = get_db()
    cur = conn.cursor()
    if cur.execute("SELECT COUNT(*) FROM access_keys").fetchone()[0] < 10000:
        seed_access_keys(cur, count=10000)
        conn.commit()
    else:
        _write_keys_txt_file(cur)
    conn.close()
    return send_file(KEYS_TXT_PATH, as_attachment=True, download_name='10000_access_keys.txt', mimetype='text/plain')


@app.route('/api/admin/notify', methods=['POST'])
@login_required
@admin_required
def send_notification():
    data = request.get_json() or {}
    title = data.get('title', '').strip()
    message = data.get('message', '').strip()
    if not title or not message:
        return jsonify({'success': False, 'message': 'Title aur Message dono likhein!'}), 400
    conn = get_db()
    conn.execute("INSERT INTO notifications (title, message, created_ts, dismissed_by_users) VALUES (?, ?, ?, '[]')", (title, message, time.time()))
    conn.commit()
    conn.close()
    return jsonify({'success': True, 'message': 'Notification bhej di gayi!'})


@app.route('/api/admin/toggle_ss_blocker', methods=['POST'])
@login_required
@admin_required
def toggle_ss_blocker():
    conn = get_db()
    curr = conn.execute("SELECT screenshot_blocker FROM site_settings WHERE id = 1").fetchone()['screenshot_blocker']
    new_val = 0 if curr == 1 else 1
    conn.execute("UPDATE site_settings SET screenshot_blocker = ? WHERE id = 1", (new_val,))
    conn.commit()
    conn.close()
    return jsonify({'success': True, 'ss_enabled': bool(new_val)})


@app.route('/api/admin/users')
@login_required
@admin_required
def admin_get_users():
    conn = get_db()
    all_raw = conn.execute("SELECT * FROM users WHERE is_admin = 0").fetchall()
    for raw_u in all_raw:
        _sync_user_unlock_expiry(conn, raw_u)
    users = conn.execute(
        "SELECT id, username, full_name, is_blocked, is_unlocked, unlock_expires_at, active_key_code, chat_warnings, last_seen FROM users WHERE is_admin = 0 ORDER BY last_seen DESC"
    ).fetchall()
    conn.close()
    now = datetime.now(timezone.utc)
    now_ts = time.time()
    user_list = []
    for u in users:
        try:
            dt_last = datetime.fromisoformat(u['last_seen'])
            if dt_last.tzinfo is None:
                dt_last = dt_last.replace(tzinfo=timezone.utc)
            is_online = (now - dt_last).total_seconds() < 35
        except Exception:
            is_online = False
        exp = u['unlock_expires_at'] if 'unlock_expires_at' in u.keys() else None
        rem_sec = max(0, int(float(exp) - now_ts)) if (u['is_unlocked'] == 1 and exp) else 0
        user_list.append({
            'id': u['id'],
            'username': u['username'],
            'full_name': u['full_name'],
            'is_blocked': u['is_blocked'],
            'chat_warnings': int(u['chat_warnings'] or 0),
            'is_unlocked': u['is_unlocked'] == 1 and rem_sec > 0,
            'remaining_seconds': rem_sec,
            'active_key_code': u['active_key_code'] or '',
            'is_online': is_online
        })
    return jsonify(user_list)


@app.route('/api/admin/toggle_block/<int:user_id>', methods=['POST'])
@login_required
@admin_required
def toggle_block(user_id):
    conn = get_db()
    user = conn.execute("SELECT is_blocked, last_device_fp FROM users WHERE id = ?", (user_id,)).fetchone()
    if user:
        new_blocked = 0 if user['is_blocked'] else 1
        if new_blocked == 0:
            conn.execute("UPDATE users SET is_blocked = 0, chat_warnings = 0 WHERE id = ?", (user_id,))
            conn.execute("DELETE FROM blocked_devices WHERE user_id = ?", (user_id,))
            if user['last_device_fp']:
                conn.execute("DELETE FROM blocked_devices WHERE device_fp = ?", (user['last_device_fp'],))
        else:
            conn.execute("UPDATE users SET is_blocked = 1 WHERE id = ?", (user_id,))
            if user['last_device_fp']:
                conn.execute(
                    "INSERT OR REPLACE INTO blocked_devices (device_fp, user_id, reason, blocked_at) VALUES (?, ?, 'Blocked by Admin', ?)",
                    (user['last_device_fp'], user_id, time.time())
                )
        conn.commit()
    conn.close()
    return jsonify({'success': True})


@app.route('/admin/add_course', methods=['POST'])
@login_required
@admin_required
def add_course():
    try:
        title = request.form.get('title', '').strip()
        category = _normalize_category(request.form.get('category', ''), title=title)
        cat_label = CATEGORY_LABELS.get(category, 'Class 10')
        description = request.form.get('description', '').strip() or f'{cat_label} Batch • Complete CBSE Latest Syllabus'
        tag = request.form.get('tag', '').strip() or 'New'
        validity = request.form.get('validity', '').strip() or '30 Mar 2027'
        banner = request.files.get('banner')
        banner_link = (request.form.get('banner_link') or '').strip()

        if not title or (not banner_link and (not banner or not banner.filename)):
            return jsonify({'success': False, 'message': 'Course Title aur Banner Image ya Banner Link zaroori hai!'}), 400

        if banner_link:
            banner_url = banner_link
        else:
            safe_name = secure_filename(banner.filename) or 'banner.png'
            filename = f"{int(datetime.now(timezone.utc).timestamp())}_{safe_name}"
            banner.save(os.path.join(app.config['UPLOAD_FOLDER'], 'banners', filename))
            banner_url = f"/static/uploads/banners/{filename}"

        conn = get_db()
        c = conn.cursor()
        c.execute(
            "INSERT INTO courses (title, category, description, tag, validity, banner_path) VALUES (?, ?, ?, ?, ?, ?)",
            (title, category, description, tag, validity, banner_url)
        )
        course_id = c.lastrowid

        child_to_parent = {}
        for parent_lbl, children in HIERARCHICAL_PORTALS.get(category, {}).items():
            for ch_s in children:
                child_to_parent[ch_s.lower()] = parent_lbl

        syllabus_map = SYLLABUS_BY_CATEGORY.get(category, SYLLABUS_BY_CATEGORY['class_10'])
        for subj_name, chapter_list in syllabus_map.items():
            parent_lbl = child_to_parent.get(subj_name.lower(), '')
            c.execute(
                "INSERT INTO subjects (course_id, name, parent_subject) VALUES (?, ?, ?)",
                (course_id, subj_name, parent_lbl)
            )
            subject_id = c.lastrowid
            for ch_name in chapter_list:
                c.execute("INSERT INTO chapters (subject_id, name) VALUES (?, ?)", (subject_id, ch_name))

        c.execute(
            "INSERT INTO notifications (title, message, course_id, created_ts, dismissed_by_users) VALUES (?, ?, ?, ?, '[]')",
            ("New Batch Live!", f"'{title}' ({cat_label}) mein Science (Phy, Chem, Bio), SST (History, Civics, Geo, Eco) aur sabhi CBSE Chapters add ho gaye hain.", course_id, time.time())
        )
        conn.commit()
        conn.close()

        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return jsonify({'success': True, 'message': f"Course '{title}' ({cat_label}) ke hierarchical portals (Science -> Phy/Chem/Bio, SST -> History/Civics/Geo/Eco) aur CBSE chapters ban gaye!"})
        return redirect(url_for('admin_panel'))
    except Exception as e:
        return jsonify({'success': False, 'message': f"Course add error: {str(e)}"}), 500


@app.route('/api/admin/delete_course/<int:course_id>', methods=['POST'])
@login_required
@admin_required
def delete_course(course_id):
    conn = get_db()
    course = conn.execute("SELECT banner_path, title FROM courses WHERE id = ?", (course_id,)).fetchone()
    if not course:
        conn.close()
        return jsonify({'success': False, 'message': 'Course nahi mila!'}), 404

    mats = conn.execute("""
        SELECT m.id, m.video_path, m.pdf_path, m.thumb_path
        FROM materials m
        JOIN subjects s ON m.subject_id = s.id
        WHERE s.course_id = ?
    """, (course_id,)).fetchall()
    for m in mats:
        conn.execute("DELETE FROM comment_likes WHERE comment_id IN (SELECT id FROM comments WHERE material_id = ?)", (m['id'],))
        conn.execute("DELETE FROM comments WHERE material_id = ?", (m['id'],))
        conn.execute("DELETE FROM user_reactions WHERE material_id = ?", (m['id'],))
        for col, folder in [('video_path', 'videos'), ('pdf_path', 'pdfs'), ('thumb_path', 'thumbnails')]:
            val = m[col] if col in m.keys() else ''
            if val and not _is_external_url(val):
                _, fp = _resolve_media_disk_path(val, folder)
                if fp and os.path.isfile(fp):
                    try:
                        os.remove(fp)
                    except OSError:
                        pass

    _remove_upload_file(course['banner_path'])
    conn.execute("DELETE FROM notifications WHERE course_id = ?", (course_id,))
    conn.execute("DELETE FROM courses WHERE id = ?", (course_id,))
    conn.commit()
    conn.close()
    _auto_purge_stale_cache_and_storage(force=False)
    return jsonify({'success': True, 'message': f"Course '{course['title']}' aur uska banner delete ho gaya!"})


@app.route('/admin/add_subject', methods=['POST'])
@login_required
@admin_required
def add_subject():
    course_id = request.form.get('course_id')
    name = request.form.get('name', '').strip()
    parent_subject = request.form.get('parent_subject', '').strip()
    if course_id and name:
        conn = get_db()
        c = conn.cursor()
        c.execute("INSERT INTO subjects (course_id, name, parent_subject) VALUES (?, ?, ?)", (course_id, name, parent_subject))
        subj_id = c.lastrowid
        c.execute("INSERT INTO chapters (subject_id, name) VALUES (?, ?)", (subj_id, 'Chapter 1: Introduction & Notes'))
        conn.commit()
        conn.close()
    return redirect(url_for('admin_panel'))


@app.route('/api/admin/delete_subject/<int:subject_id>', methods=['POST'])
@login_required
@admin_required
def delete_subject(subject_id):
    conn = get_db()
    subj = conn.execute("SELECT id, name FROM subjects WHERE id = ?", (subject_id,)).fetchone()
    if not subj:
        conn.close()
        return jsonify({'success': False, 'message': 'Subject portal nahi mila!'}), 404

    mats = conn.execute(
        "SELECT id, video_path, pdf_path, thumb_path FROM materials WHERE subject_id = ?",
        (subject_id,)
    ).fetchall()
    for m in mats:
        conn.execute("DELETE FROM comment_likes WHERE comment_id IN (SELECT id FROM comments WHERE material_id = ?)", (m['id'],))
        conn.execute("DELETE FROM comments WHERE material_id = ?", (m['id'],))
        conn.execute("DELETE FROM user_reactions WHERE material_id = ?", (m['id'],))
        for col, folder in [('video_path', 'videos'), ('pdf_path', 'pdfs'), ('thumb_path', 'thumbnails')]:
            val = m[col] if col in m.keys() else ''
            if val and not _is_external_url(val):
                _, fp = _resolve_media_disk_path(val, folder)
                if fp and os.path.isfile(fp):
                    try:
                        os.remove(fp)
                    except OSError:
                        pass

    conn.execute("DELETE FROM notifications WHERE subject_id = ?", (subject_id,))
    conn.execute("DELETE FROM materials WHERE subject_id = ?", (subject_id,))
    conn.execute("DELETE FROM chapters WHERE subject_id = ?", (subject_id,))
    conn.execute("DELETE FROM subjects WHERE id = ?", (subject_id,))
    conn.commit()
    conn.close()
    return jsonify({'success': True, 'message': f"Subject portal '{subj['name']}' delete ho gaya! Baaki portals safe hain."})


@app.route('/api/admin/delete_chapter/<int:chapter_id>', methods=['POST'])
@login_required
@admin_required
def delete_chapter(chapter_id):
    conn = get_db()
    ch = conn.execute("SELECT id, name FROM chapters WHERE id = ?", (chapter_id,)).fetchone()
    if not ch:
        conn.close()
        return jsonify({'success': False, 'message': 'Chapter nahi mila!'}), 404

    mats = conn.execute(
        "SELECT id, video_path, pdf_path, thumb_path FROM materials WHERE chapter_id = ?",
        (chapter_id,)
    ).fetchall()
    for m in mats:
        conn.execute("DELETE FROM comment_likes WHERE comment_id IN (SELECT id FROM comments WHERE material_id = ?)", (m['id'],))
        conn.execute("DELETE FROM comments WHERE material_id = ?", (m['id'],))
        conn.execute("DELETE FROM user_reactions WHERE material_id = ?", (m['id'],))
        for col, folder in [('video_path', 'videos'), ('pdf_path', 'pdfs'), ('thumb_path', 'thumbnails')]:
            val = m[col] if col in m.keys() else ''
            if val and not _is_external_url(val):
                _, fp = _resolve_media_disk_path(val, folder)
                if fp and os.path.isfile(fp):
                    try:
                        os.remove(fp)
                    except OSError:
                        pass

    conn.execute("DELETE FROM notifications WHERE chapter_id = ?", (chapter_id,))
    conn.execute("DELETE FROM materials WHERE chapter_id = ?", (chapter_id,))
    conn.execute("DELETE FROM chapters WHERE id = ?", (chapter_id,))
    conn.commit()
    conn.close()
    return jsonify({'success': True, 'message': f"Chapter '{ch['name']}' delete ho gaya! Baaki chapters safe hain."})


@app.route('/admin/add_chapter', methods=['POST'])
@login_required
@admin_required
def add_chapter():
    subject_id = request.form.get('subject_id')
    name = request.form.get('name', '').strip()
    if subject_id and name:
        conn = get_db()
        conn.execute("INSERT INTO chapters (subject_id, name) VALUES (?, ?)", (subject_id, name))
        conn.commit()
        conn.close()
    return redirect(url_for('admin_panel'))


@app.route('/api/admin/upload_status/<upload_id>')
@login_required
@admin_required
def upload_chunk_status(upload_id):
    clean_id = secure_filename(upload_id)
    session_dir = os.path.join(CHUNK_FOLDER, clean_id)
    if not clean_id or not os.path.isdir(session_dir):
        return jsonify({'success': True, 'uploaded_chunks': []})
    uploaded = []
    for entry in os.listdir(session_dir):
        if entry.startswith('part_') and not entry.endswith('.tmp'):
            try:
                idx = int(entry.split('_', 1)[1])
                fp = os.path.join(session_dir, entry)
                if os.path.isfile(fp) and os.path.getsize(fp) > 0:
                    uploaded.append(idx)
            except ValueError:
                pass
    return jsonify({'success': True, 'uploaded_chunks': sorted(uploaded)})


@app.route('/api/admin/upload_chunk', methods=['POST'])
@login_required
@admin_required
def upload_chunk():
    try:
        upload_id = secure_filename(request.form.get('upload_id', ''))
        chunk_index = int(request.form.get('chunk_index', -1))
        total_chunks = int(request.form.get('total_chunks', 0))
        chunk_file = request.files.get('chunk')

        if not upload_id or not chunk_file or total_chunks < 1 or chunk_index < 0 or chunk_index >= total_chunks:
            return jsonify({'success': False, 'message': 'Invalid chunk metadata'}), 400

        session_dir = os.path.join(CHUNK_FOLDER, upload_id)
        os.makedirs(session_dir, exist_ok=True)
        final_chunk_path = os.path.join(session_dir, f"part_{chunk_index:06d}")
        tmp_chunk_path = final_chunk_path + ".tmp"

        with open(tmp_chunk_path, 'wb') as out_f:
            shutil.copyfileobj(chunk_file.stream, out_f, length=2 * 1024 * 1024)
        os.replace(tmp_chunk_path, final_chunk_path)

        return jsonify({
            'success': True,
            'chunk_index': chunk_index,
            'total_chunks': total_chunks
        })
    except Exception as e:
        return jsonify({'success': False, 'message': f'Chunk upload error: {str(e)}'}), 500


@app.route('/api/admin/assemble_status/<upload_id>')
@login_required
@admin_required
def assemble_status(upload_id):
    clean_id = secure_filename(upload_id)
    with ASSEMBLE_LOCK:
        job = ASSEMBLE_JOBS.get(clean_id)
    if not job:
        return jsonify({'success': False, 'status': 'not_found', 'message': 'Assembly job nahi mila'}), 404
    return jsonify(job)


def _background_assemble_and_save(job_params):
    upload_id = job_params['upload_id']
    total_chunks = job_params['total_chunks']
    session_dir = job_params['session_dir']
    final_video_path = job_params['final_video_path']
    video_filename = job_params['video_filename']
    pdf_filename = job_params['pdf_filename']
    thumb_filename = job_params['thumb_filename']
    subject_id = job_params['subject_id']
    chapter_id = job_params['chapter_id']
    chapter_name = job_params['chapter_name']
    title = job_params['title']
    material_type = job_params.get('material_type', 'lecture')
    raw_duration = job_params['raw_duration']

    try:
        with open(final_video_path, 'wb') as final_f:
            for idx in range(total_chunks):
                part_file = os.path.join(session_dir, f"part_{idx:06d}")
                if not os.path.exists(part_file):
                    raise RuntimeError(f'Chunk {idx + 1}/{total_chunks} missing')
                with open(part_file, 'rb') as pf:
                    shutil.copyfileobj(pf, final_f, length=8 * 1024 * 1024)
                try:
                    os.remove(part_file)
                except OSError:
                    pass
                with ASSEMBLE_LOCK:
                    if upload_id in ASSEMBLE_JOBS:
                        ASSEMBLE_JOBS[upload_id]['progress'] = int(((idx + 1) / total_chunks) * 100)

        try:
            shutil.rmtree(session_dir, ignore_errors=True)
        except Exception:
            pass

        if not os.path.isfile(final_video_path) or os.path.getsize(final_video_path) == 0:
            raise RuntimeError('Assembled video file empty (0 bytes)')

        detected_dur = _detect_video_duration_from_disk(final_video_path)
        if raw_duration and raw_duration.lower() not in ('3h 45m • 240p–720p hd', '3h 30m • 240p–720p hd', 'ultra uhd', 'detecting duration...'):
            duration = raw_duration
        elif detected_dur:
            duration = detected_dur
        else:
            duration = 'Video Lecture'

        conn = get_db()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO materials (subject_id, chapter_id, title, material_type, video_path, pdf_path, thumb_path, duration) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (subject_id, chapter_id, title, material_type, video_filename, pdf_filename, thumb_filename, duration)
        )
        material_id = cur.lastrowid

        subj = cur.execute("SELECT id, course_id, name FROM subjects WHERE id = ?", (subject_id,)).fetchone()
        subj_name = subj['name'] if subj else 'Subject'
        course_id = subj['course_id'] if subj else None

        cur.execute(
            "INSERT INTO notifications (title, message, course_id, subject_id, chapter_id, material_id, created_ts, dismissed_by_users) VALUES (?, ?, ?, ?, ?, ?, ?, '[]')",
            ("New Lecture Live!", f"{subj_name} ({chapter_name}): '{title}' ab upload ho chuka hai.", course_id, subject_id, chapter_id, material_id, time.time())
        )
        conn.commit()
        conn.close()
        _auto_purge_stale_cache_and_storage(force=False)

        with ASSEMBLE_LOCK:
            ASSEMBLE_JOBS[upload_id] = {
                'success': True,
                'status': 'done',
                'progress': 100,
                'message': f"Lecture '{title}' ({duration}) chapter '{chapter_name}' mein upload ho gaya!",
                'material_id': material_id,
                'duration': duration
            }
    except Exception as err:
        if os.path.isfile(final_video_path):
            try:
                os.remove(final_video_path)
            except OSError:
                pass
        with ASSEMBLE_LOCK:
            ASSEMBLE_JOBS[upload_id] = {
                'success': False,
                'status': 'error',
                'message': f'Video assemble error: {str(err)}'
            }


@app.route('/admin/upload_material', methods=['POST'])
@login_required
@admin_required
def upload_material():
    try:
        chapter_id_raw = request.form.get('chapter_id', '').strip()
        subject_id_raw = request.form.get('subject_id', '').strip()
        course_id_raw = request.form.get('course_id', '').strip()
        title = request.form.get('title', '').strip()
        material_type = (request.form.get('material_type', 'lecture') or 'lecture').strip().lower()
        if material_type not in ('lecture', 'dpp', 'pdf'):
            material_type = 'lecture'

        raw_duration = request.form.get('duration', '').strip()
        upload_id = secure_filename(request.form.get('upload_id', ''))
        orig_video_name = _safe_video_filename(request.form.get('video_filename', ''))
        total_chunks = int(request.form.get('total_chunks', 0) or 0)

        video_link = (request.form.get('video_link') or '').strip()
        pdf_link = (request.form.get('pdf_link') or '').strip()
        thumb_link = (request.form.get('thumb_link') or '').strip()

        video = request.files.get('video')
        pdf = request.files.get('pdf')
        thumb = request.files.get('thumbnail')

        if not title:
            return jsonify({'success': False, 'message': 'Title likhna zaroori hai!'}), 400

        conn = get_db()
        cur = conn.cursor()
        _repair_orphan_materials_and_chapters(cur)

        ch_row = None
        if chapter_id_raw:
            ch_row = cur.execute("SELECT id, subject_id, name FROM chapters WHERE id = ?", (chapter_id_raw,)).fetchone()
        if not ch_row and subject_id_raw:
            ch_row = cur.execute(
                "SELECT id, subject_id, name FROM chapters WHERE subject_id = ? ORDER BY id ASC LIMIT 1",
                (subject_id_raw,)
            ).fetchone()
            if not ch_row:
                subj_check = cur.execute("SELECT id, name FROM subjects WHERE id = ?", (subject_id_raw,)).fetchone()
                if subj_check:
                    cur.execute(
                        "INSERT INTO chapters (subject_id, name) VALUES (?, ?)",
                        (subj_check['id'], 'Chapter 1: All Lectures & Notes')
                    )
                    new_ch_id = cur.lastrowid
                    ch_row = cur.execute("SELECT id, subject_id, name FROM chapters WHERE id = ?", (new_ch_id,)).fetchone()

        if not ch_row and course_id_raw:
            first_subj = cur.execute(
                "SELECT id FROM subjects WHERE course_id = ? ORDER BY id ASC LIMIT 1",
                (course_id_raw,)
            ).fetchone()
            if first_subj:
                ch_row = cur.execute(
                    "SELECT id, subject_id, name FROM chapters WHERE subject_id = ? ORDER BY id ASC LIMIT 1",
                    (first_subj['id'],)
                ).fetchone()

        if not ch_row:
            conn.close()
            return jsonify({'success': False, 'message': 'Kripya Course, Subject aur Chapter chunein!'}), 400

        chapter_id = int(ch_row['id'])
        subject_id = int(ch_row['subject_id'])
        chapter_name = ch_row['name']
        video_stored = None
        pdf_stored = None
        thumb_stored = ''
        final_video_path = ''
        ts = int(datetime.now(timezone.utc).timestamp())

        if pdf_link:
            pdf_stored = pdf_link
        elif pdf and pdf.filename:
            p_safe = secure_filename(pdf.filename) or 'notes.pdf'
            pdf_stored = f"{ts}_{p_safe}"
            pdf.save(os.path.join(app.config['UPLOAD_FOLDER'], 'pdfs', pdf_stored))

        if thumb_link:
            thumb_stored = thumb_link
        elif thumb and thumb.filename:
            t_safe = secure_filename(thumb.filename) or 'thumb.jpg'
            thumb_stored = f"{ts}_{t_safe}"
            thumb.save(os.path.join(app.config['UPLOAD_FOLDER'], 'thumbnails', thumb_stored))

        if video_link:
            video_stored = video_link
            if not thumb_stored:
                yt_vid_id = _extract_youtube_video_id(video_link)
                if yt_vid_id:
                    thumb_stored = f"https://i.ytimg.com/vi/{yt_vid_id}/hqdefault.jpg"
        elif upload_id and total_chunks > 0:
            session_dir = os.path.join(CHUNK_FOLDER, upload_id)
            if not os.path.isdir(session_dir):
                conn.close()
                return jsonify({'success': False, 'message': 'Upload chunks nahi mile, dobara upload karein.'}), 400

            video_stored = f"{ts}_{orig_video_name}"
            final_video_path = os.path.join(app.config['UPLOAD_FOLDER'], 'videos', video_stored)
            conn.close()

            with ASSEMBLE_LOCK:
                ASSEMBLE_JOBS[upload_id] = {
                    'success': True,
                    'status': 'assembling',
                    'progress': 0,
                    'message': 'Server par full video file merge ho rahi hai...'
                }

            job_params = {
                'upload_id': upload_id,
                'total_chunks': total_chunks,
                'session_dir': session_dir,
                'final_video_path': final_video_path,
                'video_filename': video_stored,
                'pdf_filename': pdf_stored,
                'thumb_filename': thumb_stored,
                'subject_id': subject_id,
                'chapter_id': chapter_id,
                'chapter_name': chapter_name,
                'title': title,
                'material_type': material_type,
                'raw_duration': raw_duration,
            }
            threading.Thread(target=_background_assemble_and_save, args=(job_params,), daemon=True).start()
            return jsonify({
                'success': True,
                'assembling': True,
                'upload_id': upload_id,
                'message': 'Chunks uploaded! Server par video merge ho rahi hai...'
            })
        elif video and video.filename:
            v_safe = _safe_video_filename(video.filename)
            video_stored = f"{ts}_{v_safe}"
            final_video_path = os.path.join(app.config['UPLOAD_FOLDER'], 'videos', video_stored)
            video.save(final_video_path)

        if raw_duration and raw_duration.lower() not in ('3h 45m • 240p–720p hd', '3h 30m • 240p–720p hd', 'ultra uhd', 'detecting duration...'):
            duration = raw_duration
        else:
            detected_dur = _detect_video_duration_from_disk(final_video_path) if final_video_path else ''
            if detected_dur:
                duration = detected_dur
            elif material_type == 'dpp':
                duration = 'DPP Sheet'
            elif material_type == 'pdf' or (pdf_stored and not video_stored):
                duration = 'PDF Notes'
            elif video_link:
                duration = 'YT HD Stream' if _extract_youtube_video_id(video_link) else 'HD Stream Link'
            elif video_stored:
                duration = 'Video Lecture'
            else:
                duration = 'Study Material'

        cur.execute(
            "INSERT INTO materials (subject_id, chapter_id, title, material_type, video_path, pdf_path, thumb_path, duration) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (subject_id, chapter_id, title, material_type, video_stored, pdf_stored, thumb_stored, duration)
        )
        material_id = cur.lastrowid

        subj = cur.execute("SELECT id, course_id, name FROM subjects WHERE id = ?", (subject_id,)).fetchone()
        subj_name = subj['name'] if subj else 'Subject'
        course_id = subj['course_id'] if subj else None

        cur.execute(
            "INSERT INTO notifications (title, message, course_id, subject_id, chapter_id, material_id, created_ts, dismissed_by_users) VALUES (?, ?, ?, ?, ?, ?, ?, '[]')",
            ("New Lecture Live!", f"{subj_name} ({chapter_name}): '{title}' ab upload ho chuka hai.", course_id, subject_id, chapter_id, material_id, time.time())
        )
        conn.commit()
        conn.close()
        _auto_purge_stale_cache_and_storage(force=False)

        msg = f"'{title}' ({duration}) chapter '{chapter_name}' mein publish ho gaya!"
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest' or request.is_json or 'multipart/form-data' in (request.content_type or ''):
            return jsonify({'success': True, 'message': msg, 'material_id': material_id, 'duration': duration})
        return redirect(url_for('admin_panel'))
    except Exception as e:
        return jsonify({'success': False, 'message': f"Upload error: {str(e)}"}), 500


@app.route('/api/admin/delete_material/<int:material_id>', methods=['POST'])
@login_required
@admin_required
def delete_material(material_id):
    conn = get_db()
    row = conn.execute("SELECT video_path, pdf_path, thumb_path FROM materials WHERE id = ?", (material_id,)).fetchone()
    if row:
        for col, folder in [('video_path', 'videos'), ('pdf_path', 'pdfs'), ('thumb_path', 'thumbnails')]:
            val = row[col] if col in row.keys() else ''
            if val and not _is_external_url(val):
                _, fp = _resolve_media_disk_path(val, folder)
                if fp and os.path.isfile(fp):
                    try:
                        os.remove(fp)
                    except OSError:
                        pass
    conn.execute("DELETE FROM comment_likes WHERE comment_id IN (SELECT id FROM comments WHERE material_id = ?)", (material_id,))
    conn.execute("DELETE FROM comments WHERE material_id = ?", (material_id,))
    conn.execute("DELETE FROM user_reactions WHERE material_id = ?", (material_id,))
    conn.execute("DELETE FROM notifications WHERE material_id = ?", (material_id,))
    conn.execute("DELETE FROM materials WHERE id = ?", (material_id,))
    conn.commit()
    conn.close()
    return jsonify({'success': True})


@app.route('/api/admin/upload_logo', methods=['POST'])
@login_required
@admin_required
def admin_upload_logo():
    logo_file = request.files.get('logo')
    logo_link = (request.form.get('logo_link') or '').strip()
    if not logo_link and (not logo_file or not logo_file.filename):
        return jsonify({'success': False, 'message': 'Kripya logo file ya logo URL dein.'}), 400

    if logo_link:
        logo_url = logo_link
    else:
        safe_name = secure_filename(logo_file.filename) or 'logo.png'
        fname = f"site_logo_{int(datetime.now(timezone.utc).timestamp())}_{safe_name}"
        img_dir = os.path.join(BASE_DIR, 'static', 'images')
        os.makedirs(img_dir, exist_ok=True)
        logo_file.save(os.path.join(img_dir, fname))
        logo_url = f"/static/images/{fname}"

    conn = get_db()
    conn.execute("UPDATE site_settings SET logo_path = ? WHERE id = 1", (logo_url,))
    conn.commit()
    conn.close()
    return jsonify({'success': True, 'message': 'Site logo successfully save/update ho gaya!', 'logo_url': logo_url})


@app.route('/api/admin/revenue_stats')
@login_required
@admin_required
def admin_revenue_stats():
    conn = get_db()
    used_keys = conn.execute("SELECT COUNT(*) FROM access_keys WHERE is_used = 1").fetchone()[0]
    total_keys = conn.execute("SELECT COUNT(*) FROM access_keys").fetchone()[0]
    conn.close()
    per_key = 2.50
    return jsonify({
        'ad_keys_generated': used_keys,
        'total_keys_pool': total_keys,
        'total_revenue': round(used_keys * per_key, 2),
        'per_key_reward': per_key,
        'daily_limit_per_user': 3
    })


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False, threaded=True)