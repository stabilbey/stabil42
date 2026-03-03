import logging
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from collections import defaultdict
import sys
from types import ModuleType
import os
import random
import requests
import yfinance as yf
import json
import re

# Python 3.13 imghdr yaması
if 'imghdr' not in sys.modules:
    sys.modules['imghdr'] = ModuleType('imghdr')
    sys.modules['imghdr'].what = lambda f, h=None: 'jpeg'

import telebot
from telebot import types

# ==================== KONFİGÜRASYON ====================
# ANA BOT TOKENİ
TOKEN = "8436918811:AAH3Plqu8rCvF86_toDExZ54p5KxIAAZo7g"  # Quiz bot token'i ana token yapıldı

# Quiz bot ayarları
MAX_SORU = 50
MIN_SURE = 15
MAX_SURE = 60

# Finansal bot ayarları
YETKILI = 7824116833
TR_TZ = timezone(timedelta(hours=3))

# Finansal makaslar
MAKAS_ALTIN = 1.0075
MAKAS_DOVIZ = 1.0025
MAKAS_GUMUS = 1.0125
MAKAS_EURO = 1.0030
MAKAS_STERLIN = 1.0040
DISCLAIMER = "\n⚠️ Bilgilendirme amaçlıdır (Sorumluluk reddi beyanı :)"

# Logging sadece hatalar için
logging.basicConfig(level=logging.ERROR)

# Bot nesnesi
bot = telebot.TeleBot(TOKEN)

# Kapalı komutlar listesi
kapali_komutlar = []

# ==================== VERİTABANLARI ====================
# Ana dizin yolunu al
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# StabilBey konum veritabanı
KONUM_DB_PATH = os.path.join(BASE_DIR, "konumlar.db")

# Quiz veritabanı
QUIZ_DB_PATH = os.path.join(BASE_DIR, "quiz.db")

# ==================== KONUM VERİTABANI FONKSİYONLARI ====================
def get_konum_conn():
    """Konum veritabanı bağlantısı oluştur"""
    try:
        conn = sqlite3.connect(KONUM_DB_PATH, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn
    except Exception as e:
        print(f"Konum DB bağlantı hatası: {e}")
        return None

def init_konum_db():
    """Konum veritabanını başlat"""
    try:
        conn = get_konum_conn()
        if not conn:
            return False
        
        c = conn.cursor()
        c.execute('''CREATE TABLE IF NOT EXISTS konumlar (
            user_id INTEGER PRIMARY KEY,
            il TEXT,
            ilce TEXT
        )''')
        
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"Konum DB init hatası: {e}")
        return False

def konum_kaydet(user_id, il, ilce=None):
    """Kullanıcı konumunu kaydet"""
    try:
        conn = get_konum_conn()
        if not conn:
            return False
        
        c = conn.cursor()
        c.execute("INSERT OR REPLACE INTO konumlar (user_id, il, ilce) VALUES (?, ?, ?)",
                  (user_id, il, ilce))
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"Konum kaydet hatası: {e}")
        return False

def konum_oku(user_id):
    """Kullanıcı konumunu oku"""
    try:
        conn = get_konum_conn()
        if not conn:
            return None
        
        c = conn.cursor()
        c.execute("SELECT il, ilce FROM konumlar WHERE user_id = ?", (user_id,))
        row = c.fetchone()
        conn.close()
        
        if row:
            return {"il": row[0], "ilce": row[1]}
        return None
    except Exception as e:
        print(f"Konum okuma hatası: {e}")
        return None

def konum_sil(user_id):
    """Kullanıcı konumunu sil"""
    try:
        conn = get_konum_conn()
        if not conn:
            return False
        
        c = conn.cursor()
        c.execute("DELETE FROM konumlar WHERE user_id = ?", (user_id,))
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"Konum silme hatası: {e}")
        return False

# ==================== QUIZ VERİTABANI FONKSİYONLARI ====================
# Global quiz bağlantısı - her yerde kullanılacak
quiz_db = None

def get_quiz_conn():
    """Quiz veritabanı bağlantısı oluştur - her sorguda yeni bağlantı"""
    try:
        conn = sqlite3.connect(QUIZ_DB_PATH, timeout=10, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn
    except Exception as e:
        print(f"Quiz DB bağlantı hatası: {e}")
        return None

def init_quiz_db():
    """Quiz veritabanını başlat"""
    global quiz_db
    
    try:
        # Veritabanı dosyasının olduğu dizini kontrol et
        if not os.path.exists(BASE_DIR):
            os.makedirs(BASE_DIR, exist_ok=True)
        
        # Bağlantı oluştur
        conn = get_quiz_conn()
        if not conn:
            return False
        
        c = conn.cursor()
        
        # Quiz testler tablosu
        c.execute('''CREATE TABLE IF NOT EXISTS tests 
            (id TEXT PRIMARY KEY, 
             user_id INTEGER, 
             name TEXT, 
             count INTEGER, 
             time_limit INTEGER, 
             created TEXT)''')
        
        # Sorular tablosu
        c.execute('''CREATE TABLE IF NOT EXISTS questions 
            (id INTEGER PRIMARY KEY AUTOINCREMENT, 
             test_id TEXT, 
             no INTEGER, 
             photo TEXT, 
             answer TEXT)''')
        
        # Sonuçlar tablosu
        c.execute('''CREATE TABLE IF NOT EXISTS results
            (id INTEGER PRIMARY KEY AUTOINCREMENT, 
             test_id TEXT, 
             user_id INTEGER, 
             name TEXT, 
             correct INTEGER, 
             wrong INTEGER, 
             empty INTEGER, 
             net REAL, 
             date TEXT)''')
        
        # İndexler
        c.execute('CREATE INDEX IF NOT EXISTS idx_tests_user ON tests(user_id)')
        c.execute('CREATE INDEX IF NOT EXISTS idx_questions_test ON questions(test_id)')
        c.execute('CREATE INDEX IF NOT EXISTS idx_results_user ON results(user_id)')
        c.execute('CREATE INDEX IF NOT EXISTS idx_results_test ON results(test_id)')
        
        conn.commit()
        conn.close()
        
        # Global bağlantıyı oluştur
        quiz_db = sqlite3.connect(QUIZ_DB_PATH, timeout=10, check_same_thread=False)
        quiz_db.row_factory = sqlite3.Row
        
        print(f"✅ Quiz DB başlatıldı: {QUIZ_DB_PATH}")
        return True
    except Exception as e:
        print(f"Quiz DB init hatası: {e}")
        return False

def execute_query(query, params=(), fetch_one=False, fetch_all=False, commit=False):
    """Güvenli sorgu çalıştırma fonksiyonu"""
    global quiz_db
    
    try:
        # Bağlantı yoksa veya kapalıysa yeniden oluştur
        if quiz_db is None:
            quiz_db = sqlite3.connect(QUIZ_DB_PATH, timeout=10, check_same_thread=False)
            quiz_db.row_factory = sqlite3.Row
        
        cursor = quiz_db.cursor()
        cursor.execute(query, params)
        
        result = None
        if fetch_one:
            result = cursor.fetchone()
        elif fetch_all:
            result = cursor.fetchall()
        
        if commit:
            quiz_db.commit()
        
        return result
    except sqlite3.Error as e:
        print(f"SQL Hatası: {e}")
        if commit:
            try:
                quiz_db.rollback()
            except:
                pass
        return None
    except Exception as e:
        print(f"Genel hata: {e}")
        return None

# ==================== QUIZ FONKSİYONLARI (execute_query kullanarak) ====================
def get_tests(user_id):
    """Kullanıcının testlerini getir"""
    result = execute_query(
        "SELECT id, name, count, time_limit FROM tests WHERE user_id=? ORDER BY created DESC",
        (user_id,),
        fetch_all=True
    )
    if result:
        return [(row['id'], row['name'], row['count'], row['time_limit']) for row in result]
    return []

def get_questions(test_id):
    """Test sorularını getir"""
    result = execute_query(
        "SELECT no, photo, answer FROM questions WHERE test_id=? ORDER BY no",
        (test_id,),
        fetch_all=True
    )
    if result:
        return {row['no']: (row['photo'], row['answer']) for row in result}
    return {}

def get_test_stats(test_id):
    """Test istatistiklerini getir"""
    result = execute_query(
        "SELECT COUNT(*) as total, AVG(net) as avg, MAX(net) as max FROM results WHERE test_id=?",
        (test_id,),
        fetch_one=True
    )
    if result:
        return {
            'total': result['total'] or 0,
            'avg': round(result['avg'] or 0, 2),
            'max': round(result['max'] or 0, 2)
        }
    return {'total': 0, 'avg': 0, 'max': 0}

def save_test(test_id, user_id, name, count, time_limit):
    """Test kaydet"""
    return execute_query(
        "INSERT INTO tests VALUES (?,?,?,?,?,?)",
        (test_id, user_id, name, count, time_limit, datetime.now().strftime("%d.%m.%Y %H:%M")),
        commit=True
    )

def save_questions(test_id, fotolar, cevaplar):
    """Soruları kaydet"""
    try:
        cursor = quiz_db.cursor()
        for i, foto in enumerate(fotolar, 1):
            cursor.execute(
                "INSERT INTO questions (test_id, no, photo, answer) VALUES (?,?,?,?)",
                (test_id, i, foto, cevaplar[i])
            )
        quiz_db.commit()
        return True
    except Exception as e:
        print(f"Soru kaydetme hatası: {e}")
        return False

def save_result(test_id, user_id, name, correct, wrong, empty):
    """Sonuç kaydet"""
    net = correct - (wrong / 4)
    return execute_query(
        "INSERT INTO results (test_id, user_id, name, correct, wrong, empty, net, date) VALUES (?,?,?,?,?,?,?,?)",
        (test_id, user_id, name, correct, wrong, empty, net, datetime.now().strftime("%d.%m.%Y %H:%M")),
        commit=True
    )

def delete_test(test_id):
    """Test ve ilişkili tüm verileri sil"""
    try:
        execute_query("DELETE FROM questions WHERE test_id=?", (test_id,), commit=True)
        execute_query("DELETE FROM results WHERE test_id=?", (test_id,), commit=True)
        execute_query("DELETE FROM tests WHERE id=?", (test_id,), commit=True)
        return True
    except Exception as e:
        print(f"Test silme hatası: {e}")
        return False

def get_user_history(user_id, limit=10):
    """Kullanıcının geçmiş sonuçlarını getir"""
    result = execute_query('''SELECT r.date, t.name, r.correct, r.wrong, r.empty, r.net 
                              FROM results r 
                              JOIN tests t ON r.test_id = t.id 
                              WHERE r.user_id=? 
                              ORDER BY r.date DESC LIMIT ?''', 
                          (user_id, limit),
                          fetch_all=True)
    return result if result else []

def update_question_answer(test_id, question_no, new_answer):
    """Sorunun cevap anahtarını güncelle"""
    try:
        cursor = quiz_db.cursor()
        cursor.execute(
            "UPDATE questions SET answer=? WHERE test_id=? AND no=?",
            (new_answer, test_id, question_no)
        )
        quiz_db.commit()
        return cursor.rowcount > 0
    except Exception as e:
        print(f"Soru güncelleme hatası: {e}")
        return False

def delete_question(test_id, question_no):
    """Soruyu sil ve sonraki soruların numaralarını güncelle"""
    try:
        cursor = quiz_db.cursor()
        
        # Soruyu sil
        cursor.execute(
            "DELETE FROM questions WHERE test_id=? AND no=?",
            (test_id, question_no)
        )
        
        # Sonraki soruların numaralarını bir azalt
        cursor.execute(
            "UPDATE questions SET no = no - 1 WHERE test_id=? AND no > ?",
            (test_id, question_no)
        )
        
        # Testteki soru sayısını güncelle
        cursor.execute(
            "UPDATE tests SET count = count - 1 WHERE id=?",
            (test_id,)
        )
        
        quiz_db.commit()
        return True
    except Exception as e:
        print(f"Soru silme hatası: {e}")
        return False

def update_test_time_limit(test_id, new_time_limit):
    """Testin süresini güncelle"""
    try:
        cursor = quiz_db.cursor()
        cursor.execute(
            "UPDATE tests SET time_limit=? WHERE id=?",
            (new_time_limit, test_id)
        )
        quiz_db.commit()
        return True
    except Exception as e:
        print(f"Süre güncelleme hatası: {e}")
        return False

# Veritabanlarını başlat
init_konum_db()
init_quiz_db()

# ==================== PROXY SORUNU ÇÖZÜMÜ ====================
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# Bot session'ı oluştur
session = requests.Session()
retries = Retry(total=5, backoff_factor=1, status_forcelist=[500, 502, 503, 504])
session.mount('https://', HTTPAdapter(max_retries=retries))
session.proxies = None  # Proxy'leri devre dışı bırak

# Bot nesnesi
bot = telebot.TeleBot(TOKEN)
bot.session = session  # Özel session'ı kullan

# ==================== FİNANSAL FONKSİYONLAR ====================
def veri_al_piyasa(ticker, makas=1.0):
    try:
        t = yf.Ticker(ticker)
        fiyat = t.fast_info['last_price']

        if ticker == "GC=F": # Altın
            dolar = yf.Ticker("USDTRY=X").fast_info['last_price']
            spot_gram = (fiyat / 31.1035) * dolar
            satis = spot_gram * MAKAS_ALTIN
            alis = spot_gram / MAKAS_ALTIN
            return round(alis, 2), round(satis, 2)
        
        elif ticker == "SI=F": # Gümüş
            dolar = yf.Ticker("USDTRY=X").fast_info['last_price']
            spot_gram = (fiyat / 31.1035) * dolar
            satis = spot_gram * MAKAS_GUMUS
            alis = spot_gram / MAKAS_GUMUS
            return round(alis, 2), round(satis, 2)
        
        elif ticker == "USDTRY=X": # Dolar
            satis = fiyat * MAKAS_DOVIZ
            alis = fiyat / MAKAS_DOVIZ
            return round(alis, 2), round(satis, 2)
        
        elif ticker == "EURTRY=X": # Euro
            satis = fiyat * MAKAS_EURO
            alis = fiyat / MAKAS_EURO
            return round(alis, 2), round(satis, 2)
        
        elif ticker == "GBPTRY=X": # Sterlin
            satis = fiyat * MAKAS_STERLIN
            alis = fiyat / MAKAS_STERLIN
            return round(alis, 2), round(satis, 2)
        
        else:
            satis = fiyat * makas
            alis = fiyat / makas
            return round(alis, 2), round(satis, 2)
            
    except:
        return None, None

# ==================== DEV DİZİ & FİLM ARŞİVİ ====================
dizi_arsivi = [
    "Ezel", "Şahsiyet", "Behzat Ç.", "Leyla ile Mecnun", "Kurtlar Vadisi (İlk 97)", "Avrupa Yakası", "Prens", "Gibi",
    "Mezarlık", "Masum", "Kızılcık Şerbeti", "Kızıl Goncalar", "Uzak Şehir", "Taşacak Bu Deniz", "Eşref Rüya", "Gönül Dağı",
    "İkinci Bahar", "Yedi Numara", "Aşk-ı Memnu", "Muhteşem Yüzyıl", "Alef", "Bozkır", "Magarsus", "Kulüp", "Terzi",
    "Breaking Bad", "Better Call Saul", "Sherlock", "Friends", "The Office", "Game of Thrones", "Succession", "The Bear",
    "Stranger Things", "Dark", "Narcos", "Mindhunter", "Chernobyl", "The Crown", "Peaky Blinders", "Black Mirror",
    "The Last of Us", "Fallout", "The Boys", "Severance", "Shogun", "The White Lotus", "True Detective", "Fargo",
    "Euphoria (S03 Yakında!)", "Beef", "Foundation", "The Night Manager", "Hijack", "Shrinking", "The Morning Show",
    "Ted Lasso", "Rick and Morty", "Arcane", "Avatar: The Last Airbender", "The Mandalorian", "Andor", "Loki",
    "Suits", "House of Cards", "The Sopranos", "The Wire", "Mad Men", "Lost", "Prison Break", "Dexter", "Mr. Robot"
]

film_arsivi = [
    "The Godfather", "The Shawshank Redemption", "Pulp Fiction", "Inception", "Interstellar", "The Dark Knight",
    "Parasite", "Whiplash", "The Prestige", "Fight Club", "Seven", "The Matrix", "Gladiator", "Braveheart",
    "Schindler's List", "Goodfellas", "Heat", "Oldboy", "Leon: The Professional", "The Pianist", "Joker",
    "Kış Uykusu", "Bir Zamanlar Anadolu'da", "Ahlat Ağacı", "Eşkıya", "G.O.R.A.", "Vizontele", "Babam ve Oğlum",
    "Nefes: Vatan Sağolsun", "Kelebeğin Rüyası", "Ölümlü Dünya", "Cinayet Süsü", "Ayla", "Müslüm", "Cep Herkülü",
    "Avengers: Doomsday (2026)", "Dune: Part 3 (Hazırlıkta)", "28 Years Later: The Bone Temple (2026)",
    "Project Hail Mary (2026)", "Spider-Man: Brand New Day (2026)", "Scream 7 (2026)", "The Bride! (2026)",
    "Greenland 2: Migration (2026)", "D.I.S.C.O. (Giray Altınok - 2026)", "The Rip (Matt Damon - 2026)",
    "Poor Things", "Oppenheimer", "Killers of the Flower Moon", "The Zone of Interest", "Anatomy of a Fall"
]

# ==================== SINAV VE EĞLENCE ARŞİVİ ====================
tum_sinavlar = {
    "MSÜ (Askeri Öğrenci S.)": datetime(2026, 3, 1, 10, 15, tzinfo=TR_TZ),
    "EKPSS (Engelli Kamu PSS)": datetime(2026, 4, 19, 10, 0, tzinfo=TR_TZ),
    "ALES/1": datetime(2026, 5, 10, 10, 15, tzinfo=TR_TZ),
    "YKS (TYT - 1. Oturum)": datetime(2026, 6, 20, 10, 15, tzinfo=TR_TZ),
    "YKS (AYT - 2. Oturum)": datetime(2026, 6, 21, 10, 15, tzinfo=TR_TZ),
    "MEB-AGS": datetime(2026, 7, 12, 10, 0, tzinfo=TR_TZ),
    "DGS (Dikey Geçiş S.)": datetime(2026, 7, 19, 10, 15, tzinfo=TR_TZ),
    "KPSS Lisans (GK-GY)": datetime(2026, 9, 6, 10, 15, tzinfo=TR_TZ),
    "KPSS Önlisans": datetime(2026, 10, 4, 10, 15, tzinfo=TR_TZ),
    "KPSS Ortaöğretim": datetime(2026, 10, 25, 10, 15, tzinfo=TR_TZ),
}

sozler = [
    "🤫 Sessizliğini fısıltı sananlar, fırtınayı duyamaz.",
    "⏳ Zaman her şeyin ilacı değil, bazı yaraların pansumanıdır.",
    "🌙 Gökyüzüne bakmayan, yıldızları hak etmez.",
    "⚡ Cesaret korkusuzluk değil, korkağa rağmen yürümektir.",
    "🎯 Kaybetmek yolda olmaktır, yolda olmak kazanmaktır.",
    "🕶️ Gözlerin gördüğü değil, ruhun hissettiği gerçektir.",
    "🧠 Akıl yaşta değil, yaşadığını anlamlandırabilmekte.",
    "🔥 Ateşle dost ol, ama külüne razı olma.",
    "🦅 Uçmayı öğrenirken düşmeyi de göze alacaksın.",
    "🌊 Dalgalar kıyıya vurur, ama kayalar olduğu yerde kalır.",
    "🏔️ Dağlar zirvesiyle değil, eteklerindeki köylerle anlamlı.",
    "🌱 Köklerin derinse, rüzgarlardan korkma.",
    "🎭 Herkes bir rol oynar, ama en iyisi kendi olmayı başarandır.",
    "💎 Elmas olmak kolay, ama işlenmek sabır ister.",
    "🛤️ Yol uzunsa üzülme, manzara çoktur.",
    "🎪 Hayat sirki en komik palyaçoları en çok ağlayanlardan seçer.",
    "🌌 Karanlık yokluğun değil, ışığın saklandığı yerdir.",
    "🎼 Sessizlik en derin melodidir, duyanlara.",
    "🍂 Yaprak dökümü sonbaharın kederi değil, yeniden doğuşun habercisidir.",
    "🧩 Herkes bir parça, ama bütün olmak apayrı bir dert.",
    "🪐 Keşfedilmemiş evrenler kadar uzak bazen en yakınındaki.",
    "⚓ Liman güvenli ama denizler özgürlük kokar.",
    "🎨 Hayatını boyamak istiyorsan, önce fırçanı temizle.",
    "💔 Kalp kırmak kolay, ama kırıkları toplamak ömür ister.",
    "🕰️ Saatler değil, anlar biriktir; anılar saatlerden uzundur.",
    "🪞 Aynalar yüzünü gösterir, ruhunu göstermez.",
    "🎬 Film gibi yaşamak istersen, kendi senaryonu yaz.",
    "🏆 Ödül değil, yolculuğun kendisi kazandırır.",
    "🌿 Nefes almak yaşamak değil, hissetmektir mesele.",
    "🗝️ Her kapıyı açan anahtar, doğru zamanda doğru cesarettir.",
    "🔮 Gelecek bir sırdır, ama bugün yazdığın satırlar.",
    "⚖️ Adalet terazisi bazen eğri durur, doğruyu gören göz ister.",
    "🪶 Hafif ol ki rüzgar seni güzel yerlere taşısın.",
    "📡 Uzaklar yakın, yakınlar uzak olabilir; mesele sinyali yakalamakta.",
    "🎭 Maskeni çıkar ki, gerçek yüzünü gören olsun.",
    "🌪️ Fırtına öncesi sessizlik en büyük yalandır.",
    "💧 Damla olup okyanusa karışmaktansa, okyanus olup damlaları kucakla.",
    "🔦 Işık olmak istersen, önce karanlığı tanı.",
    "🧲 Çektiğin şey sensin, manyetik olan ruhun.",
    "🎡 Dönme dolap hayat; bazen tepede, bazen alçakta.",
    "🪴 Büyümek için önce kök sal, sonra güneşe uzan.",
    "⚔️ Savaşlar kazanılır ama barış en büyük zaferdir.",
    "🧭 Yönünü kaybettiysen dur, pusulan kalbin olsun.",
    "🎠 Atkarınkası hayat; dönüp durur ama hep aynı yerde.",
    "🌠 Dilek tutmak yıldıza değil, inandığın kadar.",
    "🕸️ Ağ ören örümcek değil, sabırla bekleyendir.",
    "🪙 Zenginlik cüzdanda değil, huzur bulduğun yerde.",
    "🎯 Hedefe kilitlen, ama yoldaki çiçekleri de es geçme.",
    "🧶 Hayat ipini eline al, ama düğümleri çözmeyi bil.",
    "🎼 Notaları bilmek yetmez, melodiyi hissetmek gerek.",
    "⚗️ Deneyen yanılır ama denemeyen hiçbir şey bulamaz."
]

siirler = [
    "📜 'İstanbul'u dinliyorum, gözlerim kapalı...' — Orhan Veli Kanık",
    "📜 'Ben senin en çok gülüşünü sevdim, çocukluğunu sevdim.' — Can Yücel",
    "📜 'Yaşamak şakaya gelmez, büyük bir ciddiyetle yaşayacaksın.' — Nazım Hikmet Ran",
    "📜 'Ne hasta bekler sabahı, ne taze ölüyü mezar.' — Necip Fazıl Kısakürek",
    "📜 'Seni düşünmek güzel şey, ümitli şey, dünyanın en güzel sesinden en güzel şarkıyı dinlemek gibi bir şey.' — Atilla İlhan",
    "📜 'Akşamı getiren sesleri dinle, akşamı getiren sesleri.' — Ahmet Muhip Dıranas",
    "📜 'Bir gün bütün romanları yakacağım, anlıyor musun, bir tek cümlene değişirim.' — Cemal Süreya",
    "📜 'Gözlerim gözünde aşkı sezinledi, dudaklarım adını fısıldadı.' — Ümit Yaşar Oğuzcan",
    "📜 'Gidersen, yıkılır bu şehir, bir bir düşer evlerimiz.' — Ahmet Erhan",
    "📜 'Seni anlatabilsem seni, yoksa hiç resmini yapmazdım.' — İsmet Özel",
    "📜 'Beni bana bırakın, biraz kendime geleyim.' — Cahit Zarifoğlu",
    "📜 'Senin sokağından geçerken aklıma düşüyorsun.' — Birhan Keskin",
    "📜 'Bir şiirin denize düştüğünü gördüm, mevsimlerden sonbahar.' — Didem Madak",
    "📜 'Ben çocukken ağaçlar konuşurdu, şimdi suskun, şimdi yapraksız.' — Cahit Külebi",
    "📜 'Yorgun gözlerimde biriken yaşlarla, seni arıyorum her sabah.' — Behçet Necatigil",
    "📜 'Biliyorum sana giden yollar kapalı, üstelik sen de hiçbir zaman sevmedin beni.' — Ahmet Selçuk İlkan",
    "📜 'Kim bilir kaç mevsim daha böyle geçer, kim bilir kaç bahar görür gözlerim.' — Sezai Karakoç",
    "📜 'Sessizlik bir şiirdir, en güzel mısralar söylenmeyenlerdir.' — Hüseyin Atlansoy",
    "📜 'Adını unuttuğum çiçekler gibi, boynu bükük duruyor yüreğim.' — Arif Ay",
    "📜 'Dudaklarında sigaran, yüreğinde yangın, öyle geçerdin günlerden bir gün.' — Küçük İskender",
    "📜 'Bir yanım dağlara küskün, bir yanım denizlere vurgun.' — Bedri Rahmi Eyüboğlu",
    "📜 'Bende hicran, sende vuslat, yollar ayrı, gönüller bir.' — Karacaoğlan",
    "📜 'Benim sadık yarim kara topraktır.' — Âşık Veysel Şatıroğlu",
    "📜 'Yürüyorum aynalı bir koridorda, her adımda bir başka ben çıkıyor karşıma.' — İlhan Berk",
    "📜 'Anlasana, ne çok ben var benim içimde, ne çok sen.' — Murathan Mungan"
]

zeka_sorulari = [
    {"s": "Herkesin var ama en çok kendininkini kaybetmekten korkarsın. Nedir?", "c": "Akıl"},
    {"s": "Yemek yer ama doymaz, su içer ama kanmaz. Nedir?", "c": "Ateş"},
    {"s": "İki gözüm var ama birini kapatınca her şey kaybolur. Nedir?", "c": "Rüya"},
    {"s": "Hep önünde ama asla ulaşamazsın. Nedir?", "c": "Gelecek"},
    {"s": "Kırılmaz ama kırılır, görünmez ama en çok onu ararsın. Nedir?", "c": "Umut"},
    {"s": "Her şeyi alır ama hiçbir şey vermez. Nedir?", "c": "Zaman"},
    {"s": "En çok konuşan ama hiçbir şey söylemeyen şey nedir?", "c": "Radyo"},
    {"s": "Hangi kapı açılmak için değil, kapanmak içindir?", "c": "Hapis kapısı"},
    {"s": "Dünyanın en yüksek dağı hangisidir, adını söyleyemem?", "c": "Everest (Adını söyledim ya)"},
    {"s": "Hangi hayvan hiç doğmaz ama herkes onu bilir?", "c": "Anka kuşu"},
    {"s": "Ne kadar çok alırsan, o kadar çok bırakırsın. Nedir?", "c": "Nefes"},
    {"s": "Hangi denizde balık olmaz?", "c": "Göz denizinde (gözyaşı)"},
    {"s": "Bir ağacım var, yaprakları konuşur. Nedir?", "c": "Kitap"},
    {"s": "Hangi taş suya atılınca batmaz?", "c": "Ponza taşı (bir süre yüzer)"},
    {"s": "Hangi yıl sadece bir gündür?", "c": "Yılbaşı"},
    {"s": "Herkesin önünde ama kimse göremez. Nedir?", "c": "Hava"},
    {"s": "Ne kadar uzun olursa, o kadar kısa olur. Nedir?", "c": "Ömür"},
    {"s": "Hangi saat hiç çalmaz?", "c": "Ölüm saati (belli değil)"},
    {"s": "Bir çift var, her gece birbirine kavuşur ama asla dokunamaz. Nedir?", "c": "Göz kapakları"},
    {"s": "Dünyanın en hızlı şeyi nedir, gözle görülmez ama hissedilir?", "c": "Düşünce"}
]

dogruluk_sorulari = [
    "📍 En büyük pişmanlığın ne?",
    "📍 Kimseye itiraf edemediğin bir şey var mı?",
    "📍 En çok kimi kıskanıyorsun?",
    "📍 Hayatında söylediğin en büyük yalan neydi?",
    "📍 Birini affetmekte en çok zorlandığın an hangisiydi?",
    "📍 En son ne zaman içten içe birine kötülük diledin?",
    "📍 Kiminle ilgili hayal kırıklığın büyük oldu?",
    "📍 Kendinde en çok neyi değiştirmek isterdin?",
    "📍 En derin korkun nedir?",
    "📍 Hiç bir arkadaşına ihanet ettin mi?",
    "📍 Aşk mı, para mı, neden?",
    "📍 En çok hangi hatanı tekrarlıyorsun?",
    "📍 Bir günlüğüne görünmez olsan ilk ne yapardın?",
    "📍 En son kime ve neden beddua ettin?",
    "📍 Kendini en yalnız hissettiğin an?",
    "📍 Hiç bir mektup ya da not yaktın mı?",
    "📍 En çok hangi anını silmek isterdin?",
    "📍 İntikam aldın mı hiç?",
    "📍 Sence en büyük erdem nedir, sende var mı?",
    "📍 Keşke demekten en çok yorulduğun şey?",
    "📍 Birini kaybetmekten en çok korktuğun kim?",
    "📍 Hiç gittiğin bir yoldan utandın mı?",
    "📍 Hayatının film olmasını ister misin, türü ne olurdu?",
    "📍 En büyük sırrını bilen kim?",
    "📍 Çalmayı en çok istediğin şey neydi?",
    "📍 Hiç birinin ölümünü diledin mi?",
    "📍 En çok hangi kararından şüphe ediyorsun?",
    "📍 Aynada kendine bakıp ne dersin?",
    "📍 En büyük zaafın ne?",
    "📍 Seni en iyi anlatan kelime hangisi?",
    "📍 Hiç bir şeyi unutamamak mı, her şeyi unutmak mı?",
    "📍 Öfkeliyken yaptığın en kötü şey?",
    "📍 En çok neyi özlüyorsun?",
    "📍 Hayatının aşkıyla karşılaştın mı?",
    "📍 En büyük başarın ne?",
    "📍 Kendini affetmekte en çok zorlandığın şey?",
    "📍 Birine en çok ne için minnet duydun?",
    "📍 Hiç kendinden nefret ettin mi?",
    "📍 En çok hangi anında gülüyordun ama içinde fırtınalar vardı?",
    "📍 Seni en iyi tanıyan kim, neden?",
    "📍 Kaç kişi seni gerçekten tanıyor?",
    "📍 Rüyalarının anlamını merak eder misin?",
    "📍 En çok hangi özelliğinle gurur duyuyorsun?",
    "📍 Hiç yalnızlıktan korktun mu?",
    "📍 Ölmeden önce yapmak istediğin tek şey ne?",
    "📍 En çok hangi hatanı başkalarına yansıtıyorsun?",
    "📍 Hiç birinin hayatını mahvettiğin oldu mu?",
    "📍 En büyük keşfin ne?",
    "📍 Hayatta en çok neye sinirleniyorsun?",
    "📍 Sence bu grupta en çok seni kim anlıyor?"
]

cesaret_gorevleri = [
    "⚡ Telefon rehberindeki 7. kişiyi ara ve sadece 'Dünya dönüyor' deyip kapat.",
    "⚡ Bir bardak suyu başının üstünde tutarak 2 dakika bekle.",
    "⚡ Karşındakine göz kırp ve 'Geliyorum' de.",
    "⚡ Garsonu çağır ve 'Menüden bir tane hayal kırıklığı alabilir miyim?' diye sor.",
    "⚡ Ayakkabılarını çıkar ve bir dakika çoraplarınla dans et.",
    "⚡ Telefonunun şifresini bir dakikalığına herkese aç.",
    "⚡ Bir dakika boyunca cümlelerini 'bana göre' diye bitir.",
    "⚡ En son fotoğrafını whatsapp durumuna koy ve 3 dakika bekle.",
    "⚡ Yastıkla azarlıyormuş gibi kavga et.",
    "⚡ Sağındaki kişinin saçını tarayıp fotoğrafını çek.",
    "⚡ Bir şiiri opera sanatçısı gibi oku.",
    "⚡ Limon ye ve ekşi ekşi 10 saniye bekleyerek bak.",
    "⚡ Gidip bir yabancıya 'Beni bekler misiniz?' de.",
    "⚡ Bir dakika boyunca ağlamayı dene, yapamazsan zaten cesaretsin.",
    "⚡ Kravatını ya da kemerini kafana bağla.",
    "⚡ Masadaki herkese bir hayvan taklidi yap, en iyisine puan ver.",
    "⚡ Yerde yuvarlanarak bir tur at.",
    "⚡ 'Ben bir kahkaha makinesiyim' deyip 30 saniye gül.",
    "⚡ Rastgele bir sayfa aç kitaptan, ilk gördüğün cümleyi oku ve yorumla.",
    "⚡ Kendi kendine röportaj yap, kameraman da sensin.",
    "⚡ Bir dakika boyunca kollarını aç ve uçak taklidi yap.",
    "⚡ Karşındaki kişiye 1 dakika boyunca iltifat yağdır.",
    "⚡ Bir şarkı seç ve herkesin önünde söylemeye başla.",
    "⚡ Gruptan birine 'Ben senin çorabın olmak istiyorum' de.",
    "⚡ Gözlerini kapat, birinin eline dokunarak kim olduğunu bilmeye çalış.",
    "⚡ Buzdolabına bak ve en komik sesi çıkar.",
    "⚡ 'Hayat çok güzel' diyerek odada koştur 10 saniye.",
    "⚡ Bir sandalyeye çık ve nutuk at.",
    "⚡ Pantolonunu ters giymeyi dene (üstüne).",
    "⚡ 10 kere zıpla ve her zıplayışta 'Ben geldim' de.",
    "⚡ Bir arkadaşını ara ve 'Az önce ne oldu sana?' diye sor.",
    "⚡ Eşarp varsa kafana türban gibi bağla.",
    "⚡ Birine aşk mektubu yaz ve sesli oku.",
    "⚡ Telefonunun son fotoğrafını sil, sildirmezsen cesaretin yok.",
    "⚡ Odadaki en saçma eşyayı bul ve ona bir şiir oku.",
    "⚡ Bir dakika boyunca durmadan 'çünkü' diyerek konuş.",
    "⚡ Bir şeyi yere düşür ve 'toprak' diyerek öp.",
    "⚡ Ayağının altını kokla ve tepkileri anlat.",
    "⚡ 'Ben artık bir kuşum' de ve kanat çırp.",
    "⚡ Yastıkla güreş ve yenilince ağlama numarası yap.",
    "⚡ Bir çatalı mikrofon gibi kullanıp şarkı söyle.",
    "⚡ Karşındakini güldürmeden 1 dakika anlat, güldürürsen kaybettin.",
    "⚡ Ayaklarınla bir şey çizmeye çalış.",
    "⚡ 5 dakika boyunca sadece evet diye cevap ver.",
    "⚡ 'Ben bir bilgisayarım' de ve 30 saniye 'bip bip' sesi çıkar.",
    "⚡ Bir arkadaşının telefonunu al ve kendi numarana 'Seni seviyorum' yaz.",
    "⚡ Dışarı çık ve ilk gördüğüne 'Acaba saat kaç?' diye sor.",
    "⚡ Bir bardak suyu yavaşça yere dök ve 'Büyüyoruz' de.",
    "⚡ Gözlerini kapat ve birinin kulağına fısılda 'Biliyorum'.",
    "⚡ En sevmediğin ünlünün taklidini yap.",
    "⚡ 10 saniye boyunca nefesini tut, herkes saysın."
]

# ==================== RAMAZAN & NAMAZ VAKİTLERİ ====================
def get_location(il, ilce=None):
    query = f"{ilce}, {il}, Turkey" if ilce else f"{il}, Turkey"
    url = "https://nominatim.openstreetmap.org/search"
    params = {"q": query, "format": "json", "limit": 1}
    headers = {"User-Agent": "StabilBeyBot/5.0"}

    try:
        r = requests.get(url, params=params, headers=headers, timeout=7).json()
        if not r:
            return None
        return r[0]["lat"], r[0]["lon"]
    except:
        return None

def get_prayer_times_tr(il, ilce=None):
    loc = get_location(il, ilce)
    if not loc:
        return None

    lat, lon = loc
    api = (
        "https://api.aladhan.com/v1/timings"
        f"?latitude={lat}&longitude={lon}&method=13"
    )

    try:
        t = requests.get(api, timeout=7).json()["data"]["timings"]
        return {
            "imsak": t["Fajr"],
            "gunes": t["Sunrise"],
            "ogle": t["Dhuhr"],
            "ikindi": t["Asr"],
            "aksam": t["Maghrib"],
            "yatsi": t["Isha"]
        }
    except:
        return None

def kalan_vakit(vakit_str):
    now = datetime.now(TR_TZ)
    h, m = map(int, vakit_str.split(":"))
    hedef = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if hedef < now:
        hedef += timedelta(days=1)
    diff = hedef - now
    s = int(diff.total_seconds())
    return f"{s // 3600} saat {(s % 3600) // 60} dakika"

# ==================== LINGO OYUNU ====================
WORDS = {
    4: ["ABLA", "ACİL", "AÇIK", "ADAM", "ADIM", "AĞAÇ", "AĞIR", "AĞIZ", "AKIL", "ALAN", "ALAY", "AMİN", "ANNE", "ARKA", "ARZU", "AYAK", "AYNA", "AYNI", "AYRI", "AYVA", "AZİL", "BABA", "BAHT", "BANT", "BATI", "BELA", "BERE", "BERİ", "BİNA", "BOYA", "CADI", "CİPS", "CUMA", "CÜCE", "ÇABA", "ÇAPA", "ÇATI", "ÇİFT", "ÇİLE", "ÇİNİ", "ÇIRA", "DADI", "DAİM", "DANA", "DANS", "DEDE", "DELİ", "DERE", "DERS", "DEVE", "DOĞU", "DOST", "EBAT", "ECEL", "EKŞİ", "ELÇİ", "ELİF", "ELMA", "EMEK", "EMİN", "ENSE", "ESİR", "EŞEK", "EŞYA", "ETEK", "ETİK", "EVLİ", "EZGİ", "FARE", "FARK", "FREN", "FUAR", "FÜZE", "GAGA", "GAZİ", "GECE", "GEMİ", "GIDA", "GİŞE", "GRAM", "GREV", "GRİP", "HACI", "HALE", "HALI", "HARF", "HARP", "HIRS", "HURİ", "IŞIK", "IŞIN", "İADE", "İFŞA", "İĞNE", "İLAÇ", "İMZA", "İNEK", "İSİM", "İZİN", "JALE", "JANT", "JÖLE", "JÜRİ", "KABE", "KAFA", "KALE", "KAPI", "KASA", "KATI", "KİRA", "KİVİ", "KLOR", "KOLİ", "KOVA", "KRAL", "KUĞU", "KURT", "KUZU", "LAİK", "LALE", "LİNK", "LİRA", "LOCA", "LÜKS", "MAAŞ", "MAMA", "MASA", "MAYA", "MİDE", "MODA", "MOLA", "MORG", "MÜZE", "NANE", "NENE", "NEŞE", "NİNE", "NOTA", "OBEZ", "OCAK", "ODUN", "OKUL", "OMUZ", "ONAY", "ORDU", "ORUÇ", "OTEL", "OVAL", "OYUN", "ÖDEV", "ÖDÜL", "ÖRTÜ", "ÖZET", "ÖZGÜ", "ÖZÜR", "PAÇA", "PARA", "PARE", "PARK", "PİST", "PLAJ", "PRİM", "RAKI", "REİS", "ROKA", "ROTA", "RÜKU", "SAAT", "SARI", "SEMT", "SIVI", "SORU", "SPOR", "SÜET", "ŞAKA", "ŞANS", "ŞARJ", "TAHT", "TAVA", "TOKA", "TURP", "UCUZ", "UÇAK", "UMUT", "USTA", "UŞAK", "UYDU", "UYKU", "UZAK", "UZAY", "UZUN", "ÜLKE", "ÜMİT", "ÜRÜN", "ÜZÜM", "VAKA", "VAZO", "VİNÇ", "VİZE", "YAKA", "YAPI", "YARA", "YAZI", "YÖRE", "YUVA", "ZARF", "ZEKA", "ZULA", "İKİZ", "SENE", "FELÇ", "KİST", "UÇUK", "AKNE", "APSE", "SARA", "UYUZ"],
    5: ["ABBAS", "ABİDE", "ABONE", "ACABA", "ACELE", "ADRES", "AKŞAM", "ALBAY", "ALBÜM", "ANKET", "ANLAM", "ARABA", "ARMUT", "ASLAN", "AYRAN", "BAHAR", "BAHÇE", "BALIK", "BALON", "BANKA", "BASKI", "BAVUL", "BEBEK", "BEDEN", "BEKÇİ", "BELDE", "BEYAZ", "BİBER", "BİLEK", "BİLET", "BİLGİ", "BÖLGE", "BÖREK", "BULUT", "CACIK", "CEKET", "CEVAP", "CEVİZ", "CÜMLE", "ÇAMUR", "ÇANTA", "ÇATAL", "ÇEKİÇ", "ÇİÇEK", "ÇOCUK", "ÇORAP", "ÇORBA", "ÇÖZÜM", "ÇÜRÜK", "DAİRE", "DAİMİ", "DAKİK", "DAMAR", "DEFNE", "DEMİR", "DENİZ", "DİLEK", "DİLİM", "DOLAP", "DOLMA", "DÖNER", "DUMAN", "DUVAR", "DÜĞME", "DÜNYA", "DÜZEN", "EKMEK", "ENFES", "ERKEK", "ERKEN", "EŞARP", "ETKEN", "EVLAT", "EYLÜL", "EZBER", "FELEK", "FENER", "FİLİZ", "FIRIN", "FİYAT", "FOSİL", "GAZOZ", "GİRİŞ", "GİYİM", "GÖLGE", "GÖNÜL", "GÖRÜŞ", "GÜLÜŞ", "GÜNEŞ", "GÜVEN", "GÜZEL", "HABER", "HAKEM", "HAMAK", "HAMSİ", "HAMUR", "HASTA", "HAYAT", "HESAP", "HOROZ", "HOŞAF", "HURMA", "ILGAZ", "İBRAZ", "İNKAR", "İNMEK", "İNSAN", "İSTEK", "İZMİR", "JOKEY", "KABAK", "KABLO", "KABUK", "KADIN", "KAHVE", "KALEM", "KALIN", "KANAL", "KARGO", "KASAP", "KAVUN", "KAYAK", "KAZAK", "KİTAP", "KREDİ", "KULAK", "LİMON", "LÜZUM", "MAKAS", "MASAL", "MELEZ", "MERAK", "METRE", "METRO", "MEVLA", "MEYVE", "MISIR", "MÜZİK", "NAKİT", "NALAN", "NAMUS", "NEFES", "NEHİR", "NİNNİ", "NİŞAN", "NÖBET", "OĞLAK", "OPERA", "ORTAK", "ÖRDEK", "ÖRGÜ", "PAMUK", "PANEL", "PASTA", "PELİN", "PERDE", "PİLAV", "PİLOT", "POSTA", "PROJE", "RADYO", "RAKAM", "RAMPA", "RAPOR", "RESİM", "RİTİM", "ROMAN", "SABAH", "SABUN", "SALEP", "SALON", "SANAT", "SAVCI", "SEÇİM", "SERGİ", "SİMİT", "SİNİR", "SİREN", "SİVİL", "SOKAK", "SONUÇ", "SORGU", "ŞAHİT", "ŞARAP", "ŞARKI", "ŞEHİR", "ŞEKER", "ŞEREF", "ŞİFRE", "ŞUBAT", "TABAK", "TABAN", "TAKIM", "TAMİR", "TARAK", "TARİH", "TATLI", "TAVUK", "TEKNE", "TEMEL", "TEPSİ", "TERZİ", "TİLKİ", "TORBA", "TÖREN", "TULUM", "TÜRKÜ", "TÜTÜN", "UZMAN", "VAKIF", "VAKİT", "VARİL", "VERGİ", "VİDEO", "VİŞNE", "YALAN", "YALIN", "YANAK", "YAVRU", "YEMEK", "YUMAK", "YUNUS", "YÜREK", "YÜZÜK", "ZAMAN", "ZARAR", "ZEHİR", "SAKIZ", "REKOR", "ANEMİ", "FITIK", "İSHAL", "NEZLE", "REFLÜ", "SITMA", "TİFÜS", "VARİS", "VEREM", "OTİZM", "KUDUZ", "NODÜL", "ASTIM"],
    6: ["ADALET", "ANKARA", "BALKON", "BARDAK", "BAYRAK", "BAYRAM", "BERBER", "BİRLİK", "CÜZDAN", "ÇAKMAK", "ÇEYREK", "DESTEK", "DEVLET", "DİKKAT", "DOKTOR", "DÜKKAN", "DÜŞMAN", "DÜZİNE", "EFSANE", "EĞİTİM", "ELBİSE", "FUTBOL", "GAZETE", "GÖZLÜK", "GURBET", "GÜNCEL", "HEDİYE", "HEYKEL", "HİZMET", "İSKELE", "KABİNE", "KAPTAN", "KARPUZ", "KOLTUK", "KORKUT", "KUYRUK", "MANDAL", "MERKEZ", "MUTFAK", "ORMAN", "OTOBÜS", "STABİL", "PEYNİR", "REÇETE", "SÖZLÜK", "TÜRKÇE", "YARDIM", "TAVŞAN", "ZEYTİN", "ABDEST", "ACIKLI", "AFERİN", "AKARSU", "ALERJİ", "AMATÖR", "ANLATI", "ANTİKA", "ASKERİ", "BAKKAL", "BALAYI", "BECERİ", "BENZİN", "BEYGİR", "BOYLAM", "BOZKIR", "BOZMAK", "BÜLBÜL", "CAZİBE", "CÖMERT", "COŞKUN", "ÇAPRAZ", "ÇARŞAF", "ÇELENK", "ÇEVİRİ", "ÇIPLAK", "ÇOKGEN", "DAKİKA", "DALGIÇ", "DEFTER", "DEMLİK", "DERMAN", "DIŞARI", "ECZACI", "EDİRNE", "EMANET", "ENDİŞE", "ETİKET", "FAYANS", "FISTIK", "FİLTRE", "FİNCAN", "FİZİKİ", "FOSFOR", "GALETA", "GOFRET", "HANGAR", "HARİKA", "HAYLAZ", "HAYVAN", "HAZİNE", "İBADET", "İÇECEK", "İLİŞKİ", "KADİFE", "KAFEİN", "KAKTÜS", "KAMYON", "KANEPE", "KANGAL", "KARTAL", "KISMET", "KRAKER", "LAKTÖZ", "MAKALE", "MANKEN", "MANTAR", "MATARA", "MEDENİ", "MİMARİ", "MİNARE", "NAYLON", "NEFRET", "NERGİS", "NUMUNE", "OKLAVA", "OKUMAK", "OTOGAR", "OTOYOL", "ÖNEMLİ", "ÖPÜCÜK", "ÖZVERİ", "PARFÜM", "PAROLA", "PASTEL", "PATRON", "PİYASA", "PLANET", "PROTEZ", "RAFİNE", "REPLİK", "RUSTİK", "SAĞDIÇ", "SİNYAL", "SİSTEM", "SOHBET", "SOSYAL", "SÜNGER", "ŞİMŞEK", "TABAKA", "TABİAT", "TABLET", "TAKVİM", "TAZİYE", "TERLİK", "TERMAL", "TEŞHİR", "TESPİT", "TIRNAK", "TRAFİK", "TROPİK", "ULAŞIM", "ULUSAL", "VERNİK", "VESİLE", "YAPRAK", "YOĞURT", "YÜKSEK", "ZAHMET", "ZANAAT", "ZEYBEK", "PANCAR", "VİTRİN", "YANLIŞ", "YASTIK", "YORGAN", "ZİNCİR", "PROFİL", "MANGAL", "ŞEFKAT", "ÜRETİM", "EGZEMA", "KOLERA", "MİGREN", "KANSER", "LÖSEMİ", "ARTRİT", "EMBOLİ", "BÖBREK", "CERRAH", "ECZANE"],
    7: ["AKADEMİ", "AKDENİZ", "ARKADAŞ", "BAŞKENT", "BULMACA", "CESARET", "ÇALIŞMA", "ÇERÇEVE", "DENEYİM", "DİLEKÇE", "DÜŞÜNCE", "EĞLENCE", "EKONOMİ", "EMNİYET", "ENGİNAR", "FABRİKA", "GELENEK", "GÖRÜNTÜ", "HASTANE", "İLKOKUL", "ISPANAK", "İŞLETME", "KABAHAT", "KAVANOZ", "KAZANIM", "LOKANTA", "MERHABA", "MİSAFİR", "ÖĞRENCİ", "PENCERE", "PROGRAM", "SABUNCU", "TEHLİKE", "TELEFON", "TENCERE", "TİYATRO", "TÜRKİYE", "YARIŞMA", "YETENEK", "FELAKET", "FELSEFE", "HİPOTEZ", "ISPARTA", "JEOLOJİ", "JÜPİTER", "KAMELYA", "KARİZMA", "LÖKOSİT", "MADALYA", "MALZEME", "MOBİLYA", "NAKLİYE", "NEZAKET", "OBEZİTE", "OKYANUS", "OPTİMAL", "ORGANİK", "OYUNCAK", "PALMİYE", "PALYAÇO", "PATATES", "PİYANGO", "TİCARET", "TURNUVA", "VANİLYA", "GEZEGEN", "IHLAMUR", "LANGIRT", "SİVİLCE", "ŞAHESER", "ŞÖVALYE", "UNUTMAK", "UYANMAK", "YADİGAR", "ZİYARET", "KÜRESEL", "GIRTLAK", "DİNOZOR", "TETANOZ", "DİYABET", "HEPATİT", "BRONŞİT", "GASTRİT", "ZATÜRRE", "SİNÜZİT", "BİYOPSİ", "CERRAHİ", "DİYALİZ", "GENETİK", "İNSÜLİN", "KADAVRA", "OBEZİTE", "PLASEBO", "EPİKRİZ", "RÖNTGEN", "ANATOMİ", "ALERJİK", "HİPOKSİ", "ASPİRİN", "BİYOLOG", "PATOLOG"],
    8: ["KATARAKT", "EPİLEPSİ", "PANKREAS", "TANSİYON", "MENENJİT", "ASTİGMAT", "AMELİYAT", "ÖKSÜRÜK", "PATOLOJİ", "DİYAFRAM", "ANESTEZİ", "PANKREAS", "EPİLEPSİ", "ORTOPEDİ", "KORTİZON", "PSİKOLOG", "ONKOLOJİ", "ÜROLOJİK", "SİNDİRİM"],
    9: ["AKARYAKIT", "AYRICALIK", "BAŞARISIZ", "BUZDOLABI", "DENETİMCİ", "ELEŞTİREL", "GÜVENİLİR", "HAREKETLİ", "KABİLİYET", "KÜTÜPHANE", "LİTERATÜR", "MATEMATİK", "PAZARTESİ", "PROGRAMCI", "STRATEJİK", "TEKNOLOJİ", "TOPLUMSAL", "KIRTASİYE", "MEDENİYET", "ŞİZOFRENİ", "KABAKULAK", "ROMATİZMA", "STETOSKOP", "JİNEKOLOG", "KARACİĞER", "ANESTEZİK", "ENFEKSİYO", "NÖROLOJİK", "ORTOPEDİK", "ÖZOFAGUS", "PATOLOJİK", "PSİKİYATR", "RADYOLOJİ", "TETANOZLU", "PSİKOLOJİ", "ENDOSKOPİ", "METABOLİK", "DİYABETİK", "RADYOLOJİ", "NEFROLOJİ", "BİYOLOJİK", "NÖROLOJİK", "ONKOLOJİK", "ORTOPEDİK","ADRENALİN", "OPERASYON", "İZOLASYON", "DEPRESYON", "BİYOGRAFİ"],
    10: ["AYDINLATMA", "BALIKÇILIK", "BİLGİSAYAR", "CUMHURİYET", "ÇEŞİTLİLİK", "DENEYİMSİZ", "DİSİPLİNLİ", "DÜŞÜNCESEL", "DÜŞÜNCESİZ", "FOTOĞRAFÇI", "HABERCİLİK", "HAZIRLIKLI", "İLETİŞİMCİ", "İSTİKRARLI", "KARAKTERLİ", "KİTAPÇILIK", "MERKEZİYET", "MUHASEBECİ", "PLANLAMACI", "POLİTİKACI", "PROBLEMSİZ", "PSİKOLOJİK", "SİSTEMATİK", "STRATEJİST", "SÜREKLİLİK", "TEKNOLOJİK", "TELEVİZYON", "TOLERANSLI", "ÜNİVERSİTE", "HELİKOPTER", "GELENEKSEL", "KOLESTEROL", "ANTİSEPTİK", "DERMATOLOG", "VİTAMİNSİZ", "İMMÜNOLOJİ", "TORASENTEZ","ENFEKSİYON", "KARDİYOLOG", "ARKEOLOJİK", "DİSİPLİNLİ", "REHABİLİTE"]
}

def tr_upper(text):
    return text.replace('i', 'İ').replace('ı', 'I').upper()

def get_feedback(guess, target):
    n = len(target)
    res = ["⬛"] * n
    t_list, g_list = list(target), list(guess)
    for i in range(n):
        if g_list[i] == t_list[i]:
            res[i] = "🟩"; t_list[i] = g_list[i] = None
    for i in range(n):
        if g_list[i] and g_list[i] in t_list:
            res[i] = "🟨"; t_list[t_list.index(g_list[i])] = None
    return res

class LingoGame:
    def __init__(self, chat_id):
        self.chat_id = chat_id
        self.active = False
        self.players = set()
        self.player_names = {}
        self.scores = {}
        self.word = ""
        self.guesses = []
        self.level_idx = 0
        self.levels = [4,4,4,5,5,5,6,6,6,7,7,7,8,8,8,9,9,9,10,10,10]
        self.durations = [30,30,30,40,40,40,50,50,50,60,60,60,70,70,70,80,80,80,90,90,90]
        self.last_msg_id = None
        self.round_start_time = 0
        self.missed_rounds = 0
        self.stop_timer = False
        self.revealed_indices = set()
        self.answering = False
        self.round_ended = False

    def start_round(self):
        if self.level_idx >= len(self.levels) or not self.players:
            return False

        target_len = self.levels[self.level_idx]
        self.word = random.choice(WORDS[target_len])
        self.guesses = []
        self.round_start_time = time.time()
        self.current_duration = self.durations[self.level_idx]
        
        self.round_ended = False
        self.answering = False

        self.revealed_indices = {0}
        if target_len in [7, 8]:
            self.revealed_indices.update(random.sample(range(1, target_len), 2))
        elif target_len in [9, 10]:
            self.revealed_indices.update(random.sample(range(1, target_len), 3))

        self.level_idx += 1
        return True

    def build_text(self, state="playing"):
        elapsed = time.time() - self.round_start_time
        time_left = max(0, int(self.current_duration - elapsed))

        txt = f"💎 **LINGO TURNUVASI** | Tur: {self.level_idx}/21\n"
        txt += f"📏 **{len(self.word)} Harfli Kelime** | ⌛ `{time_left}s` \n"
        txt += "--------------------------------\n"

        for g_user, g_word, g_res in self.guesses:
            letter_line = " ".join([f"{c}" for c in g_word])
            color_line = "".join(g_res)
            txt += f"👤 *{g_user}*:\n` {letter_line} `\n`{color_line}`\n\n"

        if state == "playing" and (5 - len(self.guesses)) > 0:
            display_word = []
            for i in range(len(self.word)):
                if i in self.revealed_indices:
                    display_word.append(self.word[i])
                else:
                    display_word.append(".")
            placeholders = " ".join(display_word)
            boxes = "⬜" * len(self.word)
            txt += f"Sıradaki Tahmin:\n` {placeholders} `\n`{boxes}`\n"

        if state == "won": txt += f"\n✨ **BİLDİ!** Kelime: `{self.word}`"
        elif state == "lost": txt += f"\n💀 **HAK BİTTİ!** Kelime: `{self.word}`"
        elif state == "timeout": txt += f"\n⏰ **SÜRE DOLDU!** Kelime: `{self.word}`"

        return txt

    def get_final_scores(self):
        if not self.scores: return "Puan alan olmadı."
        sorted_scores = sorted(self.scores.items(), key=lambda x: x[1], reverse=True)
        txt = "📊 **FİNAL PUAN TABLOSU** 📊\n"
        for i, (uid, score) in enumerate(sorted_scores, 1):
            emoji = "🥇" if i == 1 else "🥈" if i == 2 else "🥉" if i == 3 else "🎖"
            txt += f"{emoji} {self.player_names[uid]}: `{score}` Puan\n"
        return txt

game_sessions = {}

def round_timer(chat_id):
    game = game_sessions.get(chat_id)
    if not game: return
    end_time = time.time() + game.current_duration
    while time.time() < end_time:
        if game.stop_timer: return
        time.sleep(1)
    if game.active:
        game.round_ended = True
        game.missed_rounds += 1
        try:
            bot.send_message(chat_id, game.build_text("timeout"), parse_mode="Markdown")
        except:
            pass
        if game.missed_rounds >= 2:
            try:
                bot.send_message(chat_id, "💤Oynayan kimse yok la! Oyunu kapattım. \n\n" + game.get_final_scores(), parse_mode="Markdown")
            except:
                pass
            game_sessions.pop(chat_id, None)
        else:
            time.sleep(3)
            next_round(chat_id)

def next_round(chat_id):
    game = game_sessions.get(chat_id)
    if not game: return
    game.stop_timer = True
    if game.start_round():
        game.stop_timer = False
        try:
            msg = bot.send_message(chat_id, game.build_text(), parse_mode="Markdown")
            game.last_msg_id = msg.message_id
        except:
            pass
        threading.Thread(target=round_timer, args=(chat_id,), daemon=True).start()
    else:
        try:
            bot.send_message(chat_id, "🏁 **TURNUVA BİTTİ!**\n" + game.get_final_scores(), parse_mode="Markdown")
        except:
            pass
        game_sessions.pop(chat_id, None)

# ==================== KPSS PUAN HESAPLAMA ====================
kpss_verileri = [
    (10, 10, 59.71891), (10, 15, 61.78762), (15, 10, 62.15097), (15, 15, 64.21969),
    (20, 15, 66.65175), (15, 20, 66.28840), (20, 20, 68.72046), (25, 20, 71.15252),
    (20, 25, 70.78917), (25, 25, 73.22123), (30, 25, 75.65282), (25, 30, 75.28994),
    (30, 30, 77.72153), (35, 30, 80.15359), (30, 35, 79.79024), (35, 35, 82.22230),
    (40, 35, 84.65430), (35, 40, 84.29101), (40, 40, 86.72308), (45, 40, 89.15514),
    (40, 45, 88.79179), (45, 45, 91.22385), (50, 45, 93.65543), (45, 50, 93.29256),
    (50, 50, 95.72414), (55, 50, 98.15621), (50, 55, 97.79286), (51, 51, 96.62430),
    (52, 52, 97.52445), (53, 53, 98.42461), (54, 54, 99.32476), (55, 54, 99.81118),
    (55, 55, 100.00000)
]

hemsirelik_verileri = [
    (90.30, 53), (89.22, 106), (88.41, 172), (87.80, 245), (86.12, 589), (85.06, 950),
    (84.39, 1248), (83.29, 1986), (82.00, 3102), (81.15, 4057), (80.02, 5615), (79.11, 7082),
    (78.10, 8990), (77.10, 11255), (76.02, 13772), (75.01, 16526), (74.04, 19260), (73.00, 22448),
    (72.03, 25542), (71.02, 28748), (70.08, 32075), (69.52, 34139), (69.25, 35066), (68.55, 37000), (66.60, 44600)
]

def kpss_puan_hesapla(gy_net, gk_net, gy_yanlis=0, gk_yanlis=0):
    if gy_yanlis > 0 or gk_yanlis > 0:
        gy_net = gy_net - (gy_yanlis / 4)
        gk_net = gk_net - (gk_yanlis / 4)
    
    gy_net = max(10, min(55, gy_net))
    gk_net = max(10, min(55, gk_net))
    
    for gy, gk, puan in kpss_verileri:
        if abs(gy_net - gy) < 0.01 and abs(gk_net - gk) < 0.01:
            return round(puan, 5)
    
    puanlar = []
    agirliklar = []
    mesafeler = []
    
    for gy, gk, puan in kpss_verileri:
        uzaklik = ((gy_net - gy) ** 2 + (gk_net - gk) ** 2) ** 0.5
        mesafeler.append((uzaklik, gy, gk, puan))
    
    en_yakinlar = sorted(mesafeler, key=lambda x: x[0])[:4]
    
    for uzaklik, gy, gk, puan in en_yakinlar:
        if uzaklik > 0:
            agirlik = 1 / (uzaklik + 0.01)
            puanlar.append(puan)
            agirliklar.append(agirlik)
    
    if puanlar and agirliklar:
        toplam_agirlik = sum(agirliklar)
        agirlikli_puan = sum(p * a for p, a in zip(puanlar, agirliklar)) / toplam_agirlik
        return round(agirlikli_puan, 5)
    
    return 0

def puana_gore_hemsirelik_sirasi(puan):
    puan = float(puan)
    
    if puan > hemsirelik_verileri[0][0]:
        return "53 (veya daha iyi)"
    elif puan < hemsirelik_verileri[-1][0]:
        return "44600 (veya daha kötü)"
    
    for i in range(len(hemsirelik_verileri) - 1):
        p_ust, s_ust = hemsirelik_verileri[i]
        p_alt, s_alt = hemsirelik_verileri[i + 1]
        
        if p_alt <= puan <= p_ust:
            oran = (p_ust - puan) / (p_ust - p_alt) if p_ust != p_alt else 0
            tahmini_sira = s_ust + (s_alt - s_ust) * oran
            return f"{int(round(tahmini_sira)):,}".replace(',', '.')
    
    for p, s in hemsirelik_verileri:
        if abs(p - puan) < 0.01:
            return f"{s:,}".replace(',', '.')
    
    return "Hesaplanamadı"

# ==================== YEMEK TARİFLERİ ====================
yemek_tarifleri = {
    "1": {
        "isim": "Adana Kebap",
        "malzeme": "• 500 gr kıyma (tercihen kuzu+ dana karışık, biraz yağlı)\n• 250 gr kuyruk yağı (veya iç yağ)\n• 2 yemek kaşığı kırmızı toz biber (tatlı)\n• 1 yemek kaşığı pul biber\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı tuz\n• 1 adet kuru soğan (rendelenip suyu sıkılmış)\n• 2 diş sarımsak (rendelenmiş)\n• Şişler için: Tahta veya metal şiş",
        "tarif": "Kıymayı ve kuyruk yağını (çok ince doğranmış veya makineden çekilmiş) geniş bir kaba al. Soğan suyu, sarımsak rendesi ve tüm baharatları ekle. En az 15 dakika yoğur (elinle iyice özleşene kadar). Üzerini kapatıp buzdolabında 2-3 saat dinlendir (tercihen 1 gece). Dinlenen kıymadan parçalar kopar, şişlere geçir ve elinle düzgünce sıyırarak şekil ver (ince uzun). Mangal ateşinde veya kızgın tavada çevire çevire pişir (her tarafı kızarsın). Yanında sumaklı soğan salatası, közlenmiş biber ve domatesle servis et. Lavaşla dürüm yap, ayranla yuvarla. Adana'ya selam olsun!"
    },
    "2": {
        "isim": "İskender Kebap",
        "malzeme": "• 500 gr döner eti (hazır alabilirsin veya evde terbiyeli etten yap)\n• 2 adet pide (küp doğranmış)\n• 2 yemek kaşığı tereyağı\n• 1 çay bardağı domates sosu (rendelenmiş domates + biber salçası)\n• 1 kase yoğurt (sarımsaklı isteğe bağlı)\n• Tuz, karabiber, kekik\n• Üzeri için: Eritilmiş tereyağı, domates dilimleri, biber",
        "tarif": "Döner etini ince ince dilimle (hazır döner varsa onu kullan). Pideyi küçük küpler halinde doğra, tavada tereyağıyla hafif kızart. Servis tabağına pideleri yay, üstüne döner etlerini yerleştir. Domates sosunu bir tavada ısıt, etlerin üstüne gezdir. Sarımsaklı yoğurdu kenara koy. Bol eritilmiş tereyağını kızdır (içine kırmızı biber atabilirsin) ve en üste dök. Yanında közlenmiş biber ve domates dilimleriyle süsle. İskender'in ruhu şad olsun!"
    },
    "3": {
        "isim": "Lahmacun",
        "malzeme": "Hamur için: 4 su bardağı un, 1,5 su bardağı ılık su, 1 paket instant maya, 1 tatlı kaşığı tuz, 1 tatlı kaşığı şeker, 2 yemek kaşığı zeytinyağı.\nİç harç için: 400 gr kıyma, 2 adet kuru soğan (rendelenmiş), 2 diş sarımsak (ezilmiş), 2 adet domates (rendelenmiş), 1 yeşil biber (ince doğranmış), 1 kırmızı biber (ince doğranmış), 1/2 demet maydanoz (kıyılmış), 2 yemek kaşığı biber salçası, 1 yemek kaşığı domates salçası, 1 tatlı kaşığı pul biber, 1 tatlı kaşığı karabiber, 1 tatlı kaşığı kimyon, 1 çay bardağı zeytinyağı, tuz.",
        "tarif": "Unu yoğurma kabına al, ortasını havuz gibi aç. Maya, şeker, ılık su ekle, karıştır. Tuz ve zeytinyağını ekleyip yumuşak bir hamur yoğur. Üstünü kapat, 1 saat mayalanmaya bırak. İç harç için tüm malzemeleri (kıyma, rende soğan, sarımsak, domates, biber, maydanoz, salçalar, baharatlar, zeytinyağı, tuz) geniş bir kapta iyice yoğur (elinle güzelce karışsın). Mayalanan hamurdan mandalina büyüklüğünde bezeler kopar, unlu tezgahta incecik aç (ne kadar ince o kadar iyi). Açtığın hamurun üstüne iç harçtan sür, kenarlara taşmasın. Fırın tepsisine diz (veya taş fırın varsa taşın üstüne). 250° fırında 8-10 dakika pişir (kenarları hafif kızarana kadar). Sıcak sıcak servis et, içine maydanoz koyup limon sık, dürüm yap. Şahane!"
    },
    "4": {
        "isim": "İçli Köfte",
        "malzeme": "Dışı için: 2 su bardağı ince bulgur, 1 su bardağı irmik, 1 yemek kaşığı un, 1 yumurta, 2 yemek kaşığı biber salçası, 1 tatlı kaşığı tuz, 1 tatlı kaşığı kimyon, 1 çay kaşığı karabiber, 1 su bardağı sıcak su.\nİç harç için: 300 gr kıyma, 2 adet kuru soğan (ince doğranmış), 1 çay bardağı ceviz (iri dövülmüş), 2 yemek kaşığı sıvı yağ, 1 yemek kaşığı domates salçası, 1 yemek kaşığı biber salçası, 1 tatlı kaşığı pul biber, 1 tatlı kaşığı karabiber, 1 tatlı kaşığı kimyon, 1/2 demet maydanoz (kıyılmış), tuz.\nKızartmak için: Sıvı yağ.",
        "tarif": "İnce bulguru geniş bir kaba al, üzerine sıcak suyu dök, üstünü kapat 15 dakika şişmeye bırak. İç harç için: Soğanı sıvı yağda pembeleşene kadar kavur. Kıymayı ekle, rengi dönene kadar kavurmaya devam et. Salçaları ve baharatları ekle, biraz daha kavur. Cevizi ve ince kıyılmış maydanozu ekle, karıştır, ocaktan al, soğumaya bırak. Şişen bulgura irmik, un, yumurta, salça, tuz, kimyon, karabiber ekle, iyice yoğur (ele yapışmayan yumuşak bir hamur olsun). Ceviz büyüklüğünde parçalar kopar, baş parmağınla içini çukurlaştır, iç harcı koy, ağzını kapat (limon şekli ver). Tüm köfteler bitene kadar devam et. Kızgın yağda kızart (altın sarısı olana kadar). Sıcak sıcak servis et, yanında ayranla süper."
    },
    "5": {
        "isim": "Çiğ Köfte (Esnaf Usulü)",
        "malzeme": "• 2 su bardağı ince bulgur (çiğ köftelik)\n• 1 su bardağı isot (kırmızı pul biber, tatlı ve acı karışık)\n• 1 yemek kaşığı biber salçası\n• 1 yemek kaşığı domates salçası\n• 1 adet kuru soğan (rendelenmiş)\n• 3 diş sarımsak (ezilmiş)\n• 1 çay bardağı zeytinyağı\n• 1 çay bardağı nar ekşisi\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı kimyon\n• 1 tatlı kaşığı karabiber\n• 1/2 demet maydanoz (ince kıyılmış)\n• 1/2 demet taze soğan (ince kıyılmış)\n• 1 su bardağı ceviz içi (dövülmüş)\n• Yoğurma suyu: 1,5 su bardağı sıcak su (buz küpleriyle soğutulmuş)",
        "tarif": "İnce bulguru geniş bir leğene al. İsotu bir kaba koy, üzerini geçecek kadar sıcak su ekle, 10 dakika beklet (isot şişsin). Şişen isotu bulgura ekle. Salçaları, rende soğanı, ezilmiş sarımsağı, tuzu ve baharatları ekle. Azar azar soğuk su (buzlu su) ekleyerek yoğurmaya başla (en az 30-40 dakika yoğur, elde iyice özleşene kadar). Ara sıra elini ıslatıp yoğurmaya devam et (bulgur iyice yumuşasın, isot renk versin). Zeytinyağı ve nar ekşisini ekle, yoğurmaya devam et. En son ince kıyılmış maydanoz, taze soğan ve ceviz içini ekle, karıştır. Ceviz büyüklüğünde parçalar koparıp sık (elinde şekillensin). Marul yaprağı, limon ve nar ekşisiyle servis et. Ağzın yanarsa ayranla söndür."
    },
    "6": {
        "isim": "Mercimek Çorbası",
        "malzeme": "• 1 su bardağı kırmızı mercimek\n• 1 adet kuru soğan (yemeklik doğranmış)\n• 1 adet havuç (rendelenmiş veya küp küp)\n• 1 adet patates (küp küp)\n• 2 yemek kaşığı sıvı yağ veya tereyağı\n• 1 yemek kaşığı un (isteğe bağlı, kıvam için)\n• 1 yemek kaşığı domates salçası\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı pul biber (isteğe bağlı)\n• 1,5 litre sıcak su veya et suyu\n• Üzeri için: Tereyağı, nane, kırmızı toz biber",
        "tarif": "Tencereye sıvı yağ veya tereyağını koy, soğanı ekle, pembeleşene kadar kavur. Unu ekle, kokusu çıkana kadar kavur (çiğ un tadı gitmeli). Salçayı ekle, biraz daha kavur. Yıkanmış mercimek, havuç ve patatesi ekle. Sıcak suyu veya et suyunu ekle, karıştır. Kaynamaya başlayınca altını kıs, sebzeler ve mercimek iyice yumuşayana kadar pişir (yaklaşık 30 dakika). Çorbayı blendırdan geçir (pürüzsüz olsun). Tuz ve baharatları ekle, 5 dakika daha kaynat. Küçük bir tavada tereyağını erit, naneyi ekle, kızdır (nane kokusu çıkana kadar). Çorba kâselere konur, üstüne naneli yağ gezdirilir. Sıcak sıcak iç, için ısınsın."
    },
    "7": {
        "isim": "Ezogelin Çorbası",
        "malzeme": "• 1 su bardağı kırmızı mercimek\n• 1/2 su bardağı pirinç\n• 1/2 su bardağı ince bulgur\n• 1 adet kuru soğan (yemeklik doğranmış)\n• 2 diş sarımsak (ezilmiş)\n• 2 yemek kaşığı tereyağı + sıvı yağ\n• 2 yemek kaşığı domates salçası\n• 1 tatlı kaşığı pul biber\n• 1 tatlı kaşığı nane\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1,5 litre sıcak su veya et suyu\n• Üzeri için: Tereyağı, kırmızı biber, nane",
        "tarif": "Mercimek, pirinç ve bulguru yıkayıp süz. Tencerede tereyağı ve sıvı yağı kızdır, soğanı ekle, pembeleşene kadar kavur. Sarımsağı ekle, 1 dakika kavur. Salçayı ekle, kokusu çıkana kadar kavur. Pul biber ve naneyi ekle, karıştır. Mercimek, pirinç, bulguru ekle. Sıcak suyu ekle, karıştır. Kaynayınca altını kıs, ağzı yarı açık şekilde 40-45 dakika pişir (mercimekler ve pirinçler iyice yumuşayana kadar). Gerekirse sıcak su ekleyebilirsin. Tuz ve karabiberi ekle, 5 dakika daha kaynat. Blendırdan geçir (isteğe bağlı, pürüzsüz seviyorsan). Küçük bir tavada tereyağı erit, kırmızı toz biber ve nane ekle, kızdır. Çorbanın üstüne gezdir. Ezo gelin gibi içine dert olmasın."
    },
    "8": {
        "isim": "Tarhana Çorbası",
        "malzeme": "• 1 su bardağı ev tarhanası (veya hazır toz tarhana)\n• 2 yemek kaşığı tereyağı\n• 1 yemek kaşığı domates salçası\n• 1 tatlı kaşığı nane\n• 1 tatlı kaşığı pul biber (isteğe bağlı)\n• 5-6 su bardağı su veya et suyu\n• Tuz, karabiber",
        "tarif": "Tarhanayı bir kaseye al, üzerine 1 su bardağı soğuk su ekle, çatalla iyice karıştır (topak kalmamalı). Tencerede tereyağını erit, salçayı ekle, kokusu çıkana kadar kavur. Naneyi ve pul biberi ekle. Ezip sulandırdığın tarhanayı tencereye ekle, karıştır. Kalan suyu yavaşça ekle, topaklanmaması için sürekli çırp (tel çırpıcıyla). Kaynayana kadar orta ateşte, sonra kısık ateşte 15-20 dakika pişir (karıştırmayı unutma, dibi tutmasın). Tuzunu ve karabiberini ayarla. Sıcak sıcak servis et, üstüne tereyağı gezdirip nane serpebilirsin. Şifa niyetine."
    },
    "9": {
        "isim": "Yayla Çorbası",
        "malzeme": "• 1/2 su bardağı pirinç\n• 1 su bardağı yoğurt (tercihen süzme yoğurt daha iyi kıvam verir)\n• 1 adet yumurta sarısı\n• 1 yemek kaşığı un\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı nane\n• 1 çay kaşığı karabiber\n• 5 su bardağı su veya et suyu\n• Üzeri için: Tereyağı, kuru nane, pul biber",
        "tarif": "Pirinci yıkayıp süz. Bir tencerede suyu kaynat, pirinci ekle, yumuşayana kadar haşla (yaklaşık 15 dakika). Ayrı bir kasede yoğurt, yumurta sarısı, un ve naneyi çırp (pürüzsüz olsun). Haşlanmış pirincin suyundan 1 kepçe alıp yoğurtlu karışıma ekle, hızlıca çırp (ılınsın). Bu karışımı yavaşça tencereye ekle, sürekli karıştır (kesilmesin). Kaynayana kadar karıştırarak pişir. Kaynayınca tuz ve karabiberi ekle, 5 dakika daha pişir. Küçük bir tavada tereyağı erit, naneyi ekle, kızdır. Çorba kâselere konur, üstüne naneli yağ gezdirilir. Yayla gibi ferah."
    },
    "10": {
        "isim": "Düğün Çorbası",
        "malzeme": "• 300 gr kuzu eti (kuşbaşı, kemikli de olabilir)\n• 1 yemek kaşığı tereyağı\n• 1 yemek kaşığı un\n• 1 adet yumurta sarısı\n• 1 su bardağı yoğurt\n• 1 limon suyu\n• 6 su bardağı et suyu veya su\n• Tuz, karabiber\n• Üzeri için: Tereyağı, kırmızı biber, nane",
        "tarif": "Kuzu etini bir tencerede haşla (köpüğünü al). Haşlanan eti süz, suyunu ayır (yaklaşık 6 su bardağı olmalı). Ayrı bir tencerede tereyağını erit, unu ekle, kokusu çıkana kadar kavur (hafif sararıncaya kadar). Yavaşça et suyunu ekle, topaklanmaması için çırp. Haşlanmış etleri ekle. Ayrı bir kasede yoğurt, yumurta sarısı ve limon suyunu çırp. Çorbanın suyundan bir kepçe alıp yoğurtlu karışıma ekle, ılıştır. Bu karışımı tencereye yavaşça ekle, sürekli karıştır (kesilmesin). Tuz ve karabiberi ekle. 10-15 dakika daha kaynat. Küçük bir tavada tereyağı erit, kırmızı biber ve nane ekle, kızdır. Çorbanın üstüne gezdir. Düğünlerin vazgeçilmezi."
    },
    "11": {
        "isim": "Analı Kızlı",
        "malzeme": "Köfteler (Analar) için: 300 gr kıyma, 1 su bardağı ince bulgur, 1 yumurta, 1 yemek kaşığı un, 1 tatlı kaşığı tuz, 1 tatlı kaşığı karabiber, 1 tatlı kaşığı kimyon.\nKüçük Köfteler (Kızlar) için: 200 gr kıyma, 1/2 su bardağı ince bulgur, 1 yumurta, 1 tatlı kaşığı tuz, 1 tatlı kaşığı karabiber.\nTerbiyesi için: 1 su bardağı yoğurt, 1 yumurta sarısı, 1 yemek kaşığı un, 1 limon suyu.\nÜzeri için: Tereyağı, nane, pul biber.\nPişirme suyu: 2 litre su, 1 yemek kaşığı tuz.",
        "tarif": "Analar için: Bulguru ıslat, kıyma, yumurta, un, baharatları ekle, iyice yoğur. Cevizden biraz büyük parçalar kopar, yuvarla (içleri dolu köfte). Kızlar için: Aynı şekilde yoğur, minik nohut büyüklüğünde köfteler yap (içi boş). Geniş bir tencerede suyu kaynat, tuz ekle. Önce anaları at, 10 dakika pişir. Sonra kızları ekle, 10 dakika daha pişir. Köfteleri delikli kepçeyle al, servis tabağına diz. Terbiye için: Yoğurt, yumurta sarısı, un, limon suyunu çırp. Köftelerin suyundan 1-2 kepçe alıp terbiyeye ekle, ılıştır. Terbiyeyi tencereye yavaşça ekle, karıştırarak kaynat (kesilmesin). Kaynayan terbiyeyi köftelerin üstüne dök. Küçük bir tavada tereyağı erit, nane ve pul biber ekle, kızdır, en üste gezdir. Güneydoğu'nun en hası."
    },
    "12": {
        "isim": "Keşkek",
        "malzeme": "• 500 gr dövme buğday (aşurelik buğday da olur, bir gece önceden ıslatılmış)\n• 500 gr kuzu eti (kol veya but, kemikli de olabilir)\n• 2 yemek kaşığı tereyağı\n• 1 yemek kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 6-7 su bardağı su (et suyu tercihen)\n• Üzeri için: Tereyağı, kırmızı biber, kimyon",
        "tarif": "Buğdayı akşamdan ıslat (ertesi gün iyice şişsin). Eti ve süzülmüş buğdayı büyük bir tencereye koy. Üzerini geçecek kadar su (veya et suyu) ekle. Kısık ateşte 3-4 saat pişir (et iyice dağılana, buğday lapalaşana kadar). Gerektikçe sıcak su ekle. Pişen etin kemiklerini ayıkla, eti didikle. Tencereye tuz ve karabiber ekle. Tahta kaşıkla veya dövücüyle iyice döv (keşkek gibi olana kadar, tel tel ayrılana kadar). Servis tabağına al. Küçük bir tavada tereyağı erit, kırmızı biber ve kimyon ekle, kızdır, keşkeğin üstüne gezdir. Düğünlerin, bayramların baş tacı."
    },
    "13": {
        "isim": "Karnıyarık",
        "malzeme": "• 6 adet kemer patlıcan (orta boy)\n• 300 gr kıyma\n• 2 adet kuru soğan (yemeklik doğranmış)\n• 3 diş sarımsak (ince doğranmış)\n• 2 adet yeşil biber (doğranmış)\n• 2 adet domates (rendelenmiş veya küp küp)\n• 1 yemek kaşığı domates salçası\n• 1/2 demet maydanoz (kıyılmış)\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı pul biber\n• 1 çay bardağı sıvı yağ (kızartmak için)\n• 1 çay bardağı sıcak su\n• Üzeri için: Domates dilimleri, biber dilimleri",
        "tarif": "Patlıcanları alacalı soy (çizgili), iki tarafına da tuz serp, 20 dakika beklet (acısı çıksın, yağ çekmesin). Yıkayıp kurula. Kızgın yağda her tarafını hafif kızart (çok yumuşamasın). Kâğıt havluya al, fazla yağını çektir. İç harç için: Soğanı sıvı yağda pembeleşene kadar kavur. Kıymayı ekle, rengi dönene kadar kavur. Sarımsak ve biberi ekle, 2-3 dakika kavur. Salçayı ekle, karıştır. Domatesi ekle, suyunu çekene kadar kavur. Tuz, karabiber, pul biber ekle. Ocaktan al, maydanozu ekle, karıştır. Kızarmış patlıcanların ortasını bıçakla yar (karnını yar), ama tabanına kadar kesme, patlıcan açılsın. İç harcı patlıcanların içine doldur (biraz taşsın). Üstüne birer dilim domates ve biber koy. Patlıcanları tencereye veya fırın tepsisine diz. Sıcak suyu (salçalı su da yapabilirsin) etrafına dök. Kısık ateşte veya 180° fırında 20-25 dakika pişir. Sıcak servis et, yanında pilavla şahane."
    },
    "14": {
        "isim": "İmam Bayıldı",
        "malzeme": "• 6 adet kemer patlıcan\n• 3 adet kuru soğan (piyazlık doğranmış)\n• 5 diş sarımsak (bütün veya dilimlenmiş)\n• 3 adet domates (rendelenmiş veya küp küp)\n• 2 adet yeşil biber (doğranmış)\n• 1 çay bardağı zeytinyağı\n• 1 tatlı kaşığı toz şeker\n• 1 tatlı kaşığı tuz\n• 1/2 demet maydanoz (kıyılmış)\n• 1 su bardağı sıcak su",
        "tarif": "Patlıcanları alacalı soy, iki tarafına tuz serp, 20 dakika beklet. Yıkayıp kurula. Kızgın yağda hafifçe kızart (çok yumuşamasın). İç harç için: Soğanı zeytinyağında pembeleşene kadar kavur. Sarımsak ve biberi ekle, 2 dakika kavur. Domatesi ekle, suyunu çekene kadar pişir. Tuz, şeker ekle. Ocaktan al, maydanozu ekle. Kızarmış patlıcanların ortasını yar (karnını yar). İç harcı patlıcanların içine doldur. Patlıcanları tencereye diz. Üzerine domates dilimleri koy. Sıcak suyu (biraz zeytinyağı da ekleyebilirsin) etrafına dök. Kısık ateşte 30-35 dakika pişir (patlıcanlar iyice yumuşayana kadar). Soğuduktan sonra servis et (zeytinyağlılar soğuk yenir). Rivayete göre imam bu yemeğin lezzetine bayılıp düşmüş."
    },
    "15": {
        "isim": "Kuru Fasulye",
        "malzeme": "• 2 su bardağı kuru fasulye (akşamdan ıslatılmış)\n• 1 adet kuru soğan (yemeklik doğranmış)\n• 2 yemek kaşığı tereyağı veya sıvı yağ\n• 1 yemek kaşığı domates salçası\n• 1 yemek kaşığı biber salçası\n• 1 adet et bulyon (isteğe bağlı)\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı şeker\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı pul biber\n• 4-5 su bardağı sıcak su\n• İsteğe bağlı: Kuşbaşı et (önceden haşlanmış veya kavrulmuş)",
        "tarif": "Islanmış fasulyeyi yıkayıp süz. Düdüklü veya normal tencereye al, üzerini 2 parmak geçecek kadar su koy, haşla (düdüklüde 20 dakika, normalde 1 saat). Haşlanan fasulyeyi süz (suyunu atma, sonra kullanabilirsin). Ayrı bir tencerede yağı erit, soğanı pembeleşene kadar kavur. Salçaları ekle, kokusu çıkana kadar kavur. Haşlanmış fasulyeyi ekle, karıştır. Sıcak suyu (veya fasulye suyunu) ekle, tuz, şeker, baharatları ekle. İsteğe bağlı etleri ekle. Kısık ateşte 20-30 dakika pişir (fasulyeler iyice yumuşasın, suyunu çeksin). Ocağın altını kapat, 10 dakika dinlendir. Sıcak sıcak, üstüne pilavla servis et. Turşu ve soğanla rakipsiz."
    },
    "16": {
        "isim": "Pilav Üstü Kuru Fasulye",
        "malzeme": "Kuru fasulye için yukarıdaki tarif (15. tarif).\nPilav için: 2 su bardağı pirinç, 2,5 su bardağı sıcak su veya et suyu, 2 yemek kaşığı tereyağı, 1 yemek kaşığı sıvı yağ, 1 tatlı kaşığı tuz, 1 yemek kaşığı arpa şehriye (isteğe bağlı).",
        "tarif": "Önce kuru fasulyeyi yap (15. tarife bak). Pilav için: Pirinci sıcak tuzlu suda 20 dakika bekle, nişastası git, yıka, süz. Tencerede tereyağı ve sıvı yağı kızdır. İsteğe bağlı şehriyeyi ekle, pembeleşene kadar kavur. Süzülmüş pirinci ekle, 3-4 dakika kavur (pirinçler saydamlaşana kadar). Sıcak suyu (veya et suyunu) ekle, tuzunu at. Kaynayınca altını iyice kıs, kapağını kapat, 15 dakika pişir. Suyunu çekince ocaktan al, üstüne havlu peçete koy, 10 dakika demlendir. Servis tabağına önce pilavı koy, üstüne kuru fasulyeyi dök. Yanında turşu, soğan, cacık. Efsane!"
    },
    "17": {
        "isim": "Nohut",
        "malzeme": "• 2 su bardağı nohut (akşamdan ıslatılmış)\n• 1 adet kuru soğan (yemeklik doğranmış)\n• 2 yemek kaşığı tereyağı veya sıvı yağ\n• 1 yemek kaşığı domates salçası\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı kimyon\n• 1 çay kaşığı pul biber\n• 4-5 su bardağı sıcak su\n• İsteğe bağlı: Kuşbaşı et (önceden haşlanmış), 1 adet et bulyon",
        "tarif": "Nohutu akşamdan ıslat. Ertesi gün yıkayıp süz. Düdüklü veya normal tencereye al, üzerini 2 parmak geçecek kadar su koy, haşla (düdüklüde 25-30 dakika, normalde 1,5 saat). Haşlanan nohutu süz (suyunu atma). Ayrı bir tencerede yağı erit, soğanı pembeleşene kadar kavur. Salçayı ekle, kokusu çıkana kadar kavur. Haşlanmış nohutu ekle, karıştır. Sıcak suyu (veya nohut suyunu) ekle, tuz, baharatları ekle. İsteğe bağlı etleri ve bulyonu ekle. Kısık ateşte 20-30 dakika pişir (nohutlar iyice yumuşasın, suyunu çeksin). Sıcak servis et, yanında pilav ve turşu. Etli nohut ayrı güzel, zeytinyağlı nohut ayrı."
    },
    "18": {
        "isim": "Zeytinyağlı Yaprak Sarma",
        "malzeme": "• 500 gr salamura yaprak (taze veya salamura)\n• 2 su bardağı pirinç\n• 2 adet kuru soğan (rendelenmiş)\n• 1 çay bardağı zeytinyağı\n• 1 yemek kaşığı domates salçası\n• 1 yemek kaşığı biber salçası\n• 1/2 demet maydanoz (kıyılmış)\n• 1/2 demet dereotu (kıyılmış)\n• 1 tatlı kaşığı nane\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı yenibahar\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı şeker\n• 1 çay bardağı zeytinyağı (üzeri için)\n• 1 limon suyu\n• 2 su bardağı sıcak su",
        "tarif": "Yapraklar salamuraya varsa, sıcak suda yıka, tuzunu at. Taze yapraksa 2-3 dakika haşla. İç harç için: Soğanı zeytinyağında pembeleşene kadar kavur. Pirinci ekle, 3-4 dakika kavur (pirinç saydamlaşana kadar). Salçaları ekle, karıştır. Tuz, şeker, baharatları ekle. Bir çay bardağı sıcak su ekle, pirinç suyunu çekene kadar pişir. Ocaktan al, maydanoz ve dereotunu ekle, karıştır, soğumaya bırak. Yaprakları düz bir zemine koy, parlak kısmı alta gelsin. İç harçtan koy, iki yanını katla, sıkıca sar (rulо gibi). Tencereye diz (sarmalar sıkı olsun, pişerken açılmasın). Üstüne limon dilimleri koy. Zeytinyağı, limon suyu ve sıcak suyu ekle (sarmaların üstünü geçmesin). Üstüne bir tabak kapat (dağılmasın). Kısık ateşte 45-50 dakika pişir. Soğuduktan sonra servis et. Zeytinyağlılar böyle güzel."
    },
    "19": {
        "isim": "Etli Yaprak Sarma",
        "malzeme": "• 500 gr salamura yaprak\n• 300 gr kıyma\n• 1 su bardağı pirinç\n• 1 adet kuru soğan (rendelenmiş)\n• 1 yemek kaşığı domates salçası\n• 1 yemek kaşığı biber salçası\n• 1/2 demet maydanoz (kıyılmış)\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı kimyon\n• 1 tatlı kaşığı nane\n• 1 çay bardağı sıvı yağ\n• 2 yemek kaşığı tereyağı\n• 2 su bardağı sıcak et suyu",
        "tarif": "Yaprakları hazırla (salamurayı at, haşla). İç harç için: Kıyma, yıkanmış pirinç, rende soğan, salçalar, maydanoz, baharatlar ve sıvı yağı geniş bir kapta iyice yoğur (özleşene kadar). Yapraklara iç harçtan koy, sıkıca sar. Tencereye diz (sarmalar sıkı olsun). Üstüne tereyağı parçaları koy. Sıcak et suyunu ekle (sarmaların üstünü hafif geçsin). Üstüne bir tabak kapat. Kısık ateşte 1 saat pişir (suyunu çeksin, pişsin). Sıcak sıcak servis et, yanında sarımsaklı yoğurtla şahane."
    },
    "20": {
        "isim": "Manti (Kayseri Usulü)",
        "malzeme": "Hamur için: 3 su bardağı un, 1 su bardağı ılık su, 1 yumurta, 1 tatlı kaşığı tuz.\nİç harç için: 250 gr kıyma, 1 adet soğan (rendelenmiş), 1 tatlı kaşığı tuz, 1 tatlı kaşığı karabiber, 1 tatlı kaşığı pul biber.\nHaşlamak için: Tuzlu su.\nÜzeri için: Sarımsaklı yoğurt (1 kase yoğurt + 2 diş sarımsak). Sos için: 2 yemek kaşığı tereyağı, 1 yemek kaşığı domates veya biber salçası, 1 tatlı kaşığı kırmızı toz biber, nane.\nÜstüne: Kuru nane, sumak, pul biber.",
        "tarif": "Unu yoğurma kabına al, ortasını havuz gibi aç. Yumurta, tuz ve ılık suyu ekle. Sert bir hamur yoğur (ele yapışmayan). Üstünü kapat, 30 dakika dinlendir. İç harç için kıyma, rende soğan, tuz, karabiber, pul biberi karıştır. Dinlenen hamuru unlu tezgahta incecik aç (merdane veya oklavayla). Küçük kareler kes (2x2 cm). Her karenin ortasına iç harçtan çok az koy, iki ucundan tutup mantı şekli ver (kulak gibi). Tüm mantıları yap. Geniş bir tencerede suyu kaynat, tuz ekle. Mantıları at, 15-20 dakika haşla (yumuşayana kadar). Haşlanan mantıları süz. Servis tabağına al. Üstüne bol sarımsaklı yoğurt dök. Küçük bir tavada tereyağını erit, salçayı ekle, kırmızı biber ve naneyle kızdır. Mantının üstüne bu sosu gezdir. Üstüne kuru nane, sumak, pul biber serp. Kayseri'ye selam!"
    },
    "21": {
        "isim": "Patlıcan Musakka",
        "malzeme": "• 4 adet kemer patlıcan\n• 300 gr kıyma\n• 2 adet kuru soğan (yemeklik doğranmış)\n• 3 diş sarımsak (ince doğranmış)\n• 2 adet domates (rendelenmiş)\n• 2 adet yeşil biber (doğranmış)\n• 1 yemek kaşığı domates salçası\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı pul biber\n• 1 çay bardağı sıvı yağ (kızartmak için)\n• 1 çay bardağı sıcak su\n• 1/2 demet maydanoz (kıyılmış)",
        "tarif": "Patlıcanları alacalı soy, halka halka kes. Tuzlu suda 20 dakika beklet, acısı çıksın. Yıka, kurula. Kızgın yağda kızart, havlu kâğıtta yağını çektir. Ayrı bir tencerede kıymayı kavur (suyunu çekene kadar). Soğanı ekle, pembeleşene kadar kavur. Sarımsak ve biberi ekle, 2-3 dakika kavur. Salçayı ekle, karıştır. Domatesi ekle, suyunu çekene kadar pişir. Tuz, karabiber, pul biber ekle. Ocaktan al, maydanozu ekle. Fırın kabına önce bir sıra patlıcan diz, üstüne kıymalı harç, tekrar patlıcan. En üste domates dilimleri koy. Sıcak suyu (salçalı su olabilir) etrafına dök. 180° fırında 20 dakika pişir (üstü hafif kızarsın). Sıcak servis et, yanında pilavla."
    },
    "22": {
        "isim": "Taze Fasulye",
        "malzeme": "• 1 kg taze fasulye (kılçıkları ayıklanmış, kırılmış)\n• 1 adet kuru soğan (yemeklik doğranmış)\n• 1 adet domates (rendelenmiş)\n• 1 yemek kaşığı domates salçası\n• 1 çay bardağı zeytinyağı\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı şeker\n• 1 çay kaşığı karabiber\n• 2 su bardağı sıcak su\n• İsteğe bağlı: 200 gr kuşbaşı et (önceden haşlanmış veya kavrulmuş)",
        "tarif": "Fasulyeleri yıka, kılçıklarını ayıkla, istediğin büyüklükte kır. Tencerede zeytinyağını kızdır, soğanı pembeleşene kadar kavur. İsteğe bağlı etleri ekle, biraz daha kavur. Salçayı ekle, kokusu çıkana kadar kavur. Domatesi ekle, suyunu çekene kadar pişir. Fasulyeleri ekle, 5 dakika kavur (rengi dönsün). Sıcak suyu ekle, tuz, şeker, karabiber ekle. Kaynayınca altını kıs, kapağını kapat, 40-45 dakika pişir (fasulyeler iyice yumuşayana kadar). Sıcak servis et, yanında pilavla harika."
    },
    "23": {
        "isim": "Bamya",
        "malzeme": "• 1 kg bamya (taze veya dondurulmuş)\n• 2 adet kuru soğan (yemeklik doğranmış)\n• 200 gr kuşbaşı et (isteğe bağlı, zeytinyağlı da olabilir)\n• 2 yemek kaşığı tereyağı veya zeytinyağı\n• 1 yemek kaşığı domates salçası\n• 1 limon suyu\n• 2 su bardağı sıcak su\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı şeker",
        "tarif": "Bamyalar tazeyse başlarını koni şeklinde soy (incecik). Limonlu suda 15 dakika bekle (kararmasın). Yıka, süz. Tencerede yağı erit, soğanı pembeleşene kadar kavur. Etleri ekle, suyunu salıp çekene kadar kavur. Salçayı ekle, karıştır. Bamyaları ekle, 5 dakika kavur (çok karıştırma, ezilmesin). Sıcak suyu, limon suyunu, tuz, şeker, karabiberi ekle. Kaynayınca altını kıs, kapağı açık şekilde 30-40 dakika pişir (bamyalar yumuşayana kadar). Sıcak servis et. Ekşili sevenler limonu bol tutar."
    },
    "24": {
        "isim": "Kabak Dolması",
        "malzeme": "• 6 adet kabak (orta boy, dolmalık)\n• 300 gr kıyma\n• 1 su bardağı pirinç\n• 1 adet soğan (rendelenmiş)\n• 2 diş sarımsak (ezilmiş)\n• 1 yemek kaşığı domates salçası\n• 1/2 demet maydanoz (kıyılmış)\n• 1/2 demet dereotu (kıyılmış)\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı nane\n• 1 tatlı kaşığı yenibahar\n• 2 su bardağı sıcak su\n• 2 yemek kaşığı tereyağı\n• Üzeri için: Sarımsaklı yoğurt",
        "tarif": "Kabakları yıka, kabuklarını soy (çizgili soyabilirsin). İçlerini oyma aletiyle veya küçük bir kaşıkla oy (tabana kadar geçme, altı kapalı kalsın). İç harç için: Kıyma, yıkanmış pirinç, rende soğan, sarımsak, salça, maydanoz, dereotu, tuz ve baharatları iyice yoğur. Kabakların içini bu harçla doldur (üstte biraz boşluk bırak, pirinç şişer). Tencereye yan yana diz. Üstüne tereyağı parçaları koy. Sıcak suyu ekle. Üstüne bir tabak kapat. Kısık ateşte 45 dakika pişir (kabaklar yumuşayana kadar). Sıcak servis et, üstüne sarımsaklı yoğurt dök."
    },
    "25": {
        "isim": "Biber Dolması",
        "malzeme": "• 15 adet dolmalık biber (küçük boy)\n• 300 gr kıyma\n• 1 su bardağı pirinç\n• 1 adet soğan (rendelenmiş)\n• 2 diş sarımsak (ezilmiş)\n• 1 yemek kaşığı domates salçası\n• 1 yemek kaşığı biber salçası\n• 1/2 demet maydanoz (kıyılmış)\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı nane\n• 1 tatlı kaşığı yenibahar\n• 2 yemek kaşığı sıvı yağ\n• 2 su bardağı sıcak su\n• 2 yemek kaşığı tereyağı",
        "tarif": "Biberlerin baş kısmını kes, içini temizle (çekirdeklerini çıkar). İç harç için: Kıyma, yıkanmış pirinç, rende soğan, sarımsak, salçalar, maydanoz, tuz, baharatlar ve sıvı yağı iyice yoğur. Biberlerin içini bu harçla doldur (üstte biraz boşluk bırak). Tencereye yan yana diz. Biberlerin kesik kısımlarını domates dilimiyle kapat. Üstüne tereyağı parçaları koy. Sıcak suyu ekle. Üstüne bir tabak kapat. Kısık ateşte 50-60 dakika pişir (biberler yumuşayana kadar). Sıcak servis et, yanında yoğurtla."
    },
    "26": {
        "isim": "Domates Dolması",
        "malzeme": "• 10 adet domates (orta boy, yuvarlak)\n• 300 gr kıyma\n• 1 su bardağı pirinç\n• 1 adet soğan (rendelenmiş)\n• 2 diş sarımsak (ezilmiş)\n• 1 yemek kaşığı domates salçası\n• 1/2 demet maydanoz (kıyılmış)\n• 1/2 demet dereotu (kıyılmış)\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı nane\n• 1 tatlı kaşığı şeker\n• 2 yemek kaşığı sıvı yağ\n• 2 su bardağı sıcak su (veya domates suyu)\n• 2 yemek kaşığı tereyağı",
        "tarif": "Domateslerin üst kısmını kapak gibi kes. İçlerini küçük bir kaşıkla oy (kabuk kalınlığında). Çıkan domates içlerini ince ince doğra (iç harca eklemek için). İç harç için: Kıyma, yıkanmış pirinç, rende soğan, sarımsak, salça, maydanoz, dereotu, doğranmış domates içi, tuz, baharatlar, şeker ve sıvı yağı iyice yoğur. Domates kabuklarını bu harçla doldur (üstte boşluk bırak, pirinç şişer). Kestiğin kapakları üstüne kapat. Tencereye yan yana diz. Üstüne tereyağı parçaları koy. Sıcak suyu ekle. Üstüne bir tabak kapat. Kısık ateşte 40-45 dakika pişir (domatesler yumuşayana kadar). Sıcak veya ılık servis et."
    },
    "27": {
        "isim": "Patlıcan Dolması",
        "malzeme": "• 6 adet kemer patlıcan\n• 300 gr kıyma\n• 1 su bardağı pirinç\n• 1 adet soğan (rendelenmiş)\n• 2 diş sarımsak (ezilmiş)\n• 2 yemek kaşığı domates salçası\n• 1/2 demet maydanoz (kıyılmış)\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı kimyon\n• 1 tatlı kaşığı nane\n• 1 çay bardağı sıvı yağ\n• 2 su bardağı sıcak su\n• 2 yemek kaşığı tereyağı",
        "tarif": "Patlıcanları alacalı soy, iki tarafını tuzla, 20 dakika beklet. Yıka, kurula. Kızgın yağda hafifçe kızart (çok yumuşamasın). Kızaran patlıcanların ortasını bıçakla yar (karnını yar) ama tabana kadar kesme. İç harcı hazırla (kıyma, pirinç, soğan, sarımsak, salça, maydanoz, baharatlar, sıvı yağ karışımı). Patlıcanların içini doldur (biraz taşsın). Tencereye yan yana diz. Üstüne tereyağı parçaları koy. Sıcak suyu ekle. Üstüne bir tabak kapat. Kısık ateşte 45-50 dakika pişir (patlıcanlar iyice yumuşayana kadar). Sıcak servis et, yanında yoğurtla."
    },
    "28": {
        "isim": "Hünkar Beğendi",
        "malzeme": "Et için: 500 gr kuşbaşı dana eti, 2 yemek kaşığı tereyağı, 1 adet soğan (yemeklik doğranmış), 2 diş sarımsak, 1 yemek kaşığı domates salçası, 1 su bardağı sıcak su, tuz, karabiber, kekik.\nBeğendi için: 2 kg patlıcan (tercihen kemer patlıcan), 2 yemek kaşığı un, 2 yemek kaşığı tereyağı, 1,5 su bardağı süt, 1 çay bardağı rendelenmiş kaşar peyniri, tuz, karabiber, muskat rendesi.",
        "tarif": "Etleri tencereye al, suyunu salıp çekene kadar kavur. Tereyağı ekle, soğan ve sarımsağı ekle, pembeleşene kadar kavur. Salçayı ekle, karıştır. Sıcak suyu ekle, tuz, karabiber, kekik ekle. Kısık ateşte 1,5 saat pişir (etler yumuşayana kadar). Patlıcanları közle (ocakta veya fırında). Közlenmiş patlıcanların kabuklarını soy, ince ince kıy. Ayrı bir tencerede tereyağı erit, unu ekle, kokusu çıkana kadar kavur. Sütü yavaşça ekle, topaklanmaması için çırp. Koyulaşana kadar pişir. Kıyılmış patlıcanları ekle, karıştır. Tuz, karabiber, muskat rendesi ekle. Kaşar peynirini ekle, eriyene kadar karıştır. Servis tabağına önce beğendiyi yay, üstüne etleri koy. Üzerine kızdırılmış tereyağı (içinde kırmızı biber) gezdir. Osmanlı'dan günümüze şaheser."
    },
    "29": {
        "isim": "Ali Nazik",
        "malzeme": "• 4 adet kemer patlıcan\n• 300 gr kıyma veya kuşbaşı et\n• 1 kase yoğurt (süzme yoğurt tercihen)\n• 2 diş sarımsak (ezilmiş)\n• 2 yemek kaşığı tereyağı\n• 1 yemek kaşığı domates salçası\n• 1 adet domates (rendelenmiş)\n• 2 adet yeşil biber (doğranmış)\n• Tuz, karabiber, pul biber, kekik\n• Üzeri için: Tereyağı, kırmızı biber, nane",
        "tarif": "Patlıcanları közle (ocakta veya fırında). Kabuklarını soy, ince ince kıy. Sarımsaklı yoğurtla karıştır (tuz ekle). Servis tabağına yay. Kıymayı (veya eti) tereyağında kavur. Biberleri ekle, kavur. Domates rendesi ve salçayı ekle, suyunu çekene kadar pişir. Tuz, karabiber, pul biber, kekik ekle. Kıymalı harcı patlıcanlı yoğurdun üstüne koy. Küçük bir tavada tereyağı erit, kırmızı biber ve nane ekle, kızdır, en üste gezdir. Sıcak servis et, yanında lavaş veya pilavla."
    },
    "30": {
        "isim": "Testi Kebabı",
        "malzeme": "• 500 gr kuşbaşı dana veya kuzu eti\n• 2 adet kuru soğan (yemeklik doğranmış)\n• 4 diş sarımsak\n• 2 adet domates (küp küp)\n• 2 adet yeşil biber (doğranmış)\n• 1 yemek kaşığı domates salçası\n• 1 yemek kaşığı tereyağı\n• 1 çay bardağı sıvı yağ\n• Tuz, karabiber, kekik, pul biber\n• Testinin ağzını kapatmak için: Un, su (hamur yapmak için)",
        "tarif": "Et, soğan, sarımsak, domates, biber, salça, tereyağı, sıvı yağ, tuz ve baharatları bir kasede karıştır. Testi varsa testiye koy, yoksa güveç veya toprak tencereye. Testinin ağzını un ve suyla yaptığın hamurla kapa. Önceden ısıtılmış 180° fırında 2-2,5 saat pişir (veya kısık ateşte ocakta). Servis ederken testiyi masada kır (içindekiler dökülsün). Yanında pilav ve yoğurtla. Kapadokya'ya selam!"
    },
    "31": {
        "isim": "Çökertme Kebabı",
        "malzeme": "• 500 gr dana bonfile veya antrikot (şeritler halinde kesilmiş)\n• 4 adet patates (jülyen kesilmiş, ince şeritler)\n• 1 kase yoğurt\n• 2 diş sarımsak (ezilmiş)\n• Domates sosu için: 2 adet domates rendesi, 1 yemek kaşığı domates salçası, 1 çay bardağı sıvı yağ, tuz, kekik, karabiber\n• Marine için: 1 çay bardağı süt, 1 yemek kaşığı sirke, 1 çay kaşığı tuz, 1 çay kaşığı karabiber\n• Kızartmak için: Sıvı yağ",
        "tarif": "Etleri şeritler halinde kes. Süt, sirke, tuz, karabiber karışımında 2 saat marine et. Patatesleri jülyen kes, kızgın yağda kızart, havlu kâğıtta yağını çektir. Sarımsaklı yoğurdu hazırla (yoğurt + ezilmiş sarımsak). Domates sosu için: Soğanı kavur, domates rendesi ve salçayı ekle, pişir, tuz, kekik, karabiber ekle. Marine edilmiş etleri kızgın tavada veya ızgarada hızlıca pişir (sote gibi). Servis tabağına önce kızarmış patatesleri koy, üstüne sarımsaklı yoğurt, onun üstüne etleri, en üste domates sosu gezdir. Yanında pilavla."
    },
    "32": {
        "isim": "Patlıcan Kebabı",
        "malzeme": "• 4 adet kemer patlıcan\n• 400 gr kıyma\n• 1 adet soğan (rendelenmiş)\n• 2 diş sarımsak\n• 1 yumurta\n• 1/2 demet maydanoz (kıyılmış)\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı kimyon\n• 1 tatlı kaşığı pul biber\n• Şişler için: Metal veya tahta şiş\n• Sos için: 2 domates rendesi, 2 biber, 1 yemek kaşığı salça, tuz, kekik, sıvı yağ",
        "tarif": "Patlıcanları alacalı soy, halka halka kes. Tuzlu suda bekle. Kıymayı, soğan rendesi, sarımsak, yumurta, maydanoz, tuz ve baharatlarla iyice yoğur. Köfte harcından parçalar kopar, yassılt. Şişlere sırayla patlıcan ve köfte geçir (patlıcan, köfte, patlıcan, köfte...). Kızgın ızgarada veya tavada pişir (çevire çevire). Domates sosu için: Domates rendesi, biber, salçayı kavur, tuz ve kekik ekle. Pişen kebabı servis tabağına al, üstüne sos dök. Yanında közlenmiş biber, domates, pilavla."
    },
    "33": {
        "isim": "Tavuk Şiş",
        "malzeme": "• 600 gr tavuk göğsü (küp küp kesilmiş)\n• Marine için: 1 kase yoğurt, 2 yemek kaşığı zeytinyağı, 2 diş sarımsak (ezilmiş), 1 yemek kaşığı domates salçası, 1 tatlı kaşığı tuz, 1 tatlı kaşığı karabiber, 1 tatlı kaşığı kekik, 1 tatlı kaşığı pul biber, 1 tatlı kaşığı toz kırmızı biber\n• Şişler için: Tahta veya metal şiş\n• Yanında: Biber, domates, soğan",
        "tarif": "Tavukları küp küp kes. Marine malzemelerini bir kasede karıştır (yoğurt, zeytinyağı, sarımsak, salça, baharatlar, tuz). Tavukları bu karışıma ekle, iyice karıştır. Üstünü kapat, buzdolabında en az 2 saat (tercihen 1 gece) marine et. Marine olan tavukları şişlere geçir. Aralara biber, domates, soğan da geçirebilirsin. Kızgın ızgarada veya tavada pişir (her tarafı kızarsın). Sıcak servis et, yanında pilav ve lavaşla."
    },
    "34": {
        "isim": "Şiş Köfte",
        "malzeme": "• 500 gr kıyma (kuzu-dana karışık, yağlı olsun)\n• 1 adet soğan (rendelenmiş)\n• 2 diş sarımsak (ezilmiş)\n• 1 yumurta\n• 2 dilim bayat ekmek içi (veya 2 yemek kaşığı galeta unu)\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı kimyon\n• 1 tatlı kaşığı pul biber\n• 1 tatlı kaşığı karbonat (birkaç damla limonla)\n• Şişler için: Metal veya tahta şiş",
        "tarif": "Soğan rendesini suyunu sıkarak kullan. Kıymayı, soğan, sarımsak, yumurta, ekmek içi (veya galeta), tuz, baharatları geniş bir kaba al. Karbonatı birkaç damla limonla köpürt, kıymaya ekle. En az 15-20 dakika yoğur (iyice özleşene kadar). Üstünü kapat, buzdolabında 2 saat dinlendir. Köfte harcından parçalar kopar, şişlere geçir, elinle düzgünce sıyırarak şekil ver (ince uzun). Kızgın ızgarada veya tavada çevire çevire pişir. Sıcak servis et, yanında sumaklı soğan, közlenmiş biber, domates, lavaşla."
    },
    "35": {
        "isim": "Izgara Köfte",
        "malzeme": "• 500 gr kıyma\n• 1 adet soğan (rendelenmiş, suyu sıkılmış)\n• 2 diş sarımsak (ezilmiş)\n• 1 yumurta\n• 2 dilim bayat ekmek içi (veya 2 yemek kaşığı galeta unu)\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı kimyon\n• 1 tatlı kaşığı pul biber\n• 1 çay kaşığı karbonat",
        "tarif": "Tüm malzemeleri geniş bir kaba al, iyice yoğur (15-20 dakika). Üstünü kapat, buzdolabında en az 1 saat dinlendir. Köfte harcından cevizden biraz büyük parçalar kopar, yuvarla, hafifçe yassılt (köfte şekli ver). Kızgın ızgarada veya yapışmaz tavada pişir (her iki tarafı kızarsın). Sıcak servis et, yanında pilav, bulgur pilavı, salata, soğanlı ezme, közlenmiş biber-domatesle."
    },
    "36": {
        "isim": "Saç Kavurma",
        "malzeme": "• 500 gr kuşbaşı kuzu veya dana eti (yağlı kısımlardan)\n• 2 adet kuru soğan (yemeklik doğranmış)\n• 2 adet yeşil biber (doğranmış)\n• 2 adet domates (küp küp)\n• 3 diş sarımsak (ince doğranmış)\n• 2 yemek kaşığı tereyağı\n• 2 yemek kaşığı sıvı yağ\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı kekik\n• 1 tatlı kaşığı pul biber",
        "tarif": "Saç tavayı veya geniş bir tavanın altını kızdır. Tereyağı ve sıvı yağı ekle. Etleri ekle, yüksek ateşte suyunu salıp çekene kadar kavur (etler mühürlensin). Soğan ve sarımsağı ekle, pembeleşene kadar kavur. Biberleri ekle, 2-3 dakika kavur. Domatesleri ekle, suyunu çekene kadar pişir. Tuz ve baharatları ekle, karıştır. Kısık ateşte 5 dakika daha pişir. Sıcak sıcak servis et, yanında lavaş, ayranla. Sacın dibindeki yağa ekmek banmak ayrı güzel."
    },
    "37": {
        "isim": "Et Sote",
        "malzeme": "• 500 gr kuşbaşı dana eti\n• 2 adet kuru soğan (yemeklik doğranmış)\n• 2 adet yeşil biber (doğranmış)\n• 2 adet domates (küp küp)\n• 2 diş sarımsak (ince doğranmış)\n• 1 yemek kaşığı domates salçası\n• 2 yemek kaşığı tereyağı\n• 2 yemek kaşığı sıvı yağ\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı kekik\n• 1 tatlı kaşığı pul biber\n• 1 su bardağı sıcak su",
        "tarif": "Eti tencereye al, suyunu salıp çekene kadar kavur. Tereyağı ve sıvı yağı ekle. Soğan ve sarımsağı ekle, pembeleşene kadar kavur. Biberleri ekle, 2-3 dakika kavur. Salçayı ekle, karıştır, kokusu çıksın. Domatesleri ekle, suyunu çekene kadar pişir. Sıcak suyu ekle, tuz ve baharatları ekle. Kısık ateşte 30-40 dakika pişir (etler iyice yumuşayana kadar). Sıcak servis et, yanında pilav, makarna veya bulgur pilavıyla."
    },
    "38": {
        "isim": "Kuzu Tandır",
        "malzeme": "• 1,5 kg kuzu kol veya but (büyük parça halinde, kemikli)\n• 4 diş sarımsak\n• 2 yemek kaşığı tereyağı\n• 1 yemek kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı kekik\n• 1 tatlı kaşığı kimyon\n• 1 çay bardağı sıcak su\n• Fırın poşeti veya güveç kabı",
        "tarif": "Eti yıka, kurula. Her tarafına tuz, karabiber, kekik, kimyon sür. Sarımsakları ince dilimle, etin üzerine ve aralarına yerleştir. Fırın poşetine eti koy, tereyağını ekle, ağzını bağla (birkaç yerinden delik aç buhar çıksın). Veya güvece koy, üstünü kapat. Önceden ısıtılmış 160° fırında 3-4 saat pişir (et kemikten ayrılana kadar). Son 30 dakika poşeti aç veya üstü açık pişir (üstü hafif kızarsın). Fırından al, biraz dinlendir, servis et. Yanında pilav, közlenmiş sebzelerle. Tandır gibi yumuşacık."
    },
    "39": {
        "isim": "Fırında Tavuk (Patatesli)",
        "malzeme": "• 1 bütün tavuk veya 8 adet tavuk parçaları (but, baget, kanat)\n• 5 adet patates (halka veya küp doğranmış)\n• 2 adet soğan (halka doğranmış)\n• 2 adet biber (doğranmış)\n• 4 diş sarımsak (bütün)\n• Marine için: 1 kase yoğurt, 2 yemek kaşığı zeytinyağı, 1 yemek kaşığı domates salçası, 1 yemek kaşığı biber salçası, 1 tatlı kaşığı tuz, 1 tatlı kaşığı karabiber, 1 tatlı kaşığı kekik, 1 tatlı kaşığı pul biber, 1 tatlı kaşığı kırmızı toz biber",
        "tarif": "Tavukları yıka, kurula. Marine malzemelerini bir kasede karıştır, tavukları bu karışıma bulayıp en az 2 saat (tercihen 1 gece) buzdolabında dinlendir. Patatesleri, soğanları, biberleri ve sarımsakları geniş bir fırın tepsisine yay. Üzerine tuz, karabiber, kekik, zeytinyağı gezdir. Marine olmuş tavukları sebzelerin üstüne diz. Tavukların üstüne marine sosundan da sür. Önceden ısıtılmış 200° fırında üstü kızarana kadar (yaklaşık 1 saat) pişir (tavukların cinsi büyüklüğüne göre süre değişir, piştiğinden emin ol). Sıcak servis et, yanında pilavla."
    },
    "40": {
        "isim": "Tavuk Sote",
        "malzeme": "• 500 gr tavuk göğsü (kuşbaşı doğranmış)\n• 2 adet kuru soğan (yemeklik doğranmış)\n• 2 adet yeşil biber (doğranmış)\n• 2 adet domates (rendelenmiş veya küp küp)\n• 2 diş sarımsak (ince doğranmış)\n• 1 yemek kaşığı domates salçası\n• 2 yemek kaşığı sıvı yağ\n• 2 yemek kaşığı tereyağı\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı kekik\n• 1 tatlı kaşığı pul biber\n• 1 çay bardağı sıcak su",
        "tarif": "Tavukları sıvı yağda suyunu salıp çekene kadar kavur (hafif kızarsın). Tereyağı ekle. Soğan ve sarımsağı ekle, pembeleşene kadar kavur. Biberleri ekle, 2-3 dakika kavur. Salçayı ekle, kokusu çıkana kadar kavur. Domatesleri ekle, suyunu çekene kadar pişir. Sıcak suyu ekle, tuz ve baharatları ekle. Kısık ateşte 15-20 dakika pişir (tavuklar yumuşayana kadar). Sıcak servis et, yanında pilav, makarna veya bulgur pilavıyla."
    },
    "41": {
        "isim": "Tavuklu Pilav (Tereyağlı)",
        "malzeme": "• 2 su bardağı pirinç\n• 500 gr tavuk göğsü veya but (haşlanmış ve didiklenmiş)\n• 3 yemek kaşığı tereyağı\n• 2 yemek kaşığı sıvı yağ\n• 1 yemek kaşığı arpa şehriye\n• 2,5 su bardağı sıcak tavuk suyu\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1 çay kaşığı safran veya zerdeçal (isteğe bağlı, renk için)",
        "tarif": "Tavuğu haşla, suyunu süz (pilav için sakla). Haşlanmış tavuğu didikle. Pirinci sıcak tuzlu suda 20 dakika bekle (nişastası gitsin), yıka, süz. Tencerede tereyağı ve sıvı yağı kızdır. Şehriyeyi ekle, pembeleşene kadar kavur. Süzülmüş pirinci ekle, 3-4 dakika kavur (pirinç saydamlaşana kadar). Sıcak tavuk suyunu ekle, tuz ve karabiber ekle. İsteğe bağlı safran veya zerdeçal ekle (renk versin). Kaynayınca altını iyice kıs, kapağını kapat, 15 dakika pişir. Suyunu çekince, didiklenmiş tavuğu pilavın üstüne yay, kapağını kapat, 10 dakika demlendir. Servis ederken karıştır. Sarı tereyağlı pilav şahane."
    },
    "42": {
        "isim": "Tavuklu Bezelye",
        "malzeme": "• 500 gr tavuk göğsü (kuşbaşı)\n• 500 gr bezelye (taze veya dondurulmuş)\n• 2 adet kuru soğan (yemeklik doğranmış)\n• 2 adet havuç (küp küp doğranmış)\n• 2 diş sarımsak\n• 2 yemek kaşığı tereyağı\n• 2 yemek kaşığı sıvı yağ\n• 1 yemek kaşığı un\n• 1 su bardağı süt\n• 1 su bardağı tavuk suyu\n• Tuz, karabiber, dereotu",
        "tarif": "Tavukları sıvı yağda suyunu salıp çekene kadar kavur (hafif kızarsın). Tereyağı ekle. Soğan ve sarımsağı ekle, pembeleşene kadar kavur. Havuçları ekle, 5 dakika kavur. Bezelyeleri ekle, karıştır. Unu ekle, 1 dakika kavur. Sütü ve tavuk suyunu ekle, karıştır (topaklanmasın). Tuz, karabiber ekle. Kısık ateşte 20-25 dakika pişir (bezelyeler yumuşayana kadar). Ocaktan almadan önce kıyılmış dereotu ekle, karıştır. Sıcak servis et, yanında pilavla."
    },
    "43": {
        "isim": "Fırında Tavuk Kanat",
        "malzeme": "• 1 kg tavuk kanadı\n• Marine için: 2 yemek kaşığı zeytinyağı, 2 yemek kaşığı domates salçası, 1 yemek kaşığı biber salçası, 1 tatlı kaşığı tuz, 1 tatlı kaşığı karabiber, 1 tatlı kaşığı kekik, 1 tatlı kaşığı pul biber, 1 tatlı kaşığı kırmızı toz biber, 4 diş sarımsak (ezilmiş), 1 limon suyu\n• Sos için: 2 yemek kaşığı bal veya pekmez, 1 yemek kaşığı soya sosu (isteğe bağlı)",
        "tarif": "Kanatları yıka, kurula. Marine malzemelerini bir kasede karıştır (bal/pekmez hariç). Kanatları bu karışıma bulayıp buzdolabında en az 2 saat marine et. Fırın tepsisine yağlı kâğıt ser, kanatları diz. Önceden ısıtılmış 200° fırında 30 dakika pişir. Sos için bal/pekmez ve soya sosunu karıştır. Kanatları fırından çıkar, bu sosu fırçayla sür. Tekrar fırına ver, 10-15 dakika daha pişir (üstü kızarsın). Sıcak servis et, yanında patates kızartması, soslar (ranch, ketçap, mayonez) ve yeşillikle."
    },
    "44": {
        "isim": "Kokoreç",
        "malzeme": "• 1 kg temizlenmiş kokoreç (kuzu veya dana bağırsağı, baharatlı)\n• 1 adet domates (rendelenmiş)\n• 1 adet yeşil biber (ince doğranmış)\n• 1 tatlı kaşığı kekik\n• 1 tatlı kaşığı pul biber\n• 1 tatlı kaşığı kimyon\n• 1 tatlı kaşığı karabiber\n• Tuz\n• Zeytinyağı\n• Servis için: Yarım ekmek, domates, biber turşusu, maydanoz, sumaklı soğan",
        "tarif": "Hazır kokoreç aldıysan (baharatlanmış, şişe geçirilmiş), onu kullan. Yoksa kokoreççiden hazır almanı tavsiye ederim. Kokoreç şişini mangal ateşinde veya özel kokoreç ızgarasında çevire çevire pişir (dışı kızarsın). Pişen kokoreci şişten bıçakla sıyır, doğra. Ayrı bir tavada biraz yağ kızdır, doğranmış kokoreci, rendelenmiş domatesi, biberi ekle, baharatları (kekik, pul biber, kimyon, karabiber, tuz) ekle, karıştır. Ekmeğin içine koy, domates, biber turşusu, maydanoz, sumaklı soğan ekle. Afiyet olsun. Sokak lezzetlerinin kralı."
    },
    "45": {
        "isim": "Beyti Kebabı",
        "malzeme": "Köfte için: 400 gr kıyma, 1 soğan rendesi, 2 diş sarımsak, 1 yumurta, 1 çay bardağı galeta unu, tuz, karabiber, kimyon, pul biber.\nSarma için: 4 adet lavaş.\nSos için: 2 domates rendesi, 1 yemek kaşığı biber salçası, 1 yemek kaşığı tereyağı, tuz, karabiber, kekik.\nÜzeri için: Sarımsaklı yoğurt, domates sos, tereyağı.",
        "tarif": "Köfte malzemelerini yoğur, ince uzun köfteler yap. Tavada veya ızgarada pişir. Lavaşları ısıt. Her bir lavaşın içine pişmiş köfteleri koy, sıkıca sar (dürüm gibi). Tüm dürümleri fırın tepsisine yan yana diz. Domates sosu için: Domates rendesi, salça, tereyağı, tuz, baharatları pişir. Bu sosu dürümlerin üstüne gezdir. 180° fırında 10 dakika pişir. Servis tabağına al, üstüne sarımsaklı yoğurt dök, kızdırılmış tereyağı gezdir. Yanında patates kızartmasıyla."
    },
    "46": {
        "isim": "Cağ Kebabı",
        "malzeme": "• 1,5 kg kuzu kol veya but (tercihen bonfile, sinirsiz)\n• Marine için: 1 kase yoğurt, 2 yemek kaşığı zeytinyağı, 1 yemek kaşığı domates salçası, 1 yemek kaşığı biber salçası, 1 adet soğan (rendelenmiş, suyu sıkılmış), 4 diş sarımsak (ezilmiş), 1 tatlı kaşığı tuz, 1 tatlı kaşığı karabiber, 1 tatlı kaşığı kekik, 1 tatlı kaşığı pul biber, 1 tatlı kaşığı kırmızı toz biber",
        "tarif": "Eti ince uzun şeritler halinde kes (biftek gibi, ama daha ince). Marine malzemelerini bir kasede karıştır. Etleri bu karışıma bulayıp buzdolabında en az 4 saat (tercihen 1 gece) marine et. Marine etlerini yatay şişlere geçir (yanyana diz, sıkıştır). Özel cağ kebabı ocağında veya mangalda çevire çevire pişir. Pişen etleri bıçakla ince ince kes (tıraşlar gibi). Lavaşın içine koy, sumaklı soğan, domates, biber turşusu, maydanozla servis et. Erzurum'un hası."
    },
    "47": {
        "isim": "Alinazik",
        "malzeme": "• 4 adet kemer patlıcan\n• 300 gr kıyma\n• 1 kase yoğurt (süzme yoğurt tercihen)\n• 2 diş sarımsak (ezilmiş)\n• 2 yemek kaşığı tereyağı\n• 1 yemek kaşığı domates salçası\n• 1 adet domates (rendelenmiş)\n• 2 adet yeşil biber (doğranmış)\n• Tuz, karabiber, pul biber, kekik\n• Üzeri için: Tereyağı, kırmızı biber",
        "tarif": "Patlıcanları közle, kabuklarını soy, ince ince kıy. Sarımsaklı yoğurtla karıştır, tuz ekle. Servis tabağına yay. Kıymayı tereyağında kavur. Biberleri ekle, kavur. Domates rendesi ve salçayı ekle, suyunu çekene kadar pişir. Tuz ve baharatları ekle. Kıymalı harcı patlıcanlı yoğurdun üstüne koy. Küçük bir tavada tereyağı erit, kırmızı biber ekle, kızdır, en üste gezdir. Sıcak servis et, yanında lavaşla."
    },
    "48": {
        "isim": "Patlıcan Oturtma",
        "malzeme": "• 4 adet kemer patlıcan\n• 300 gr kıyma\n• 2 adet kuru soğan (yemeklik doğranmış)\n• 2 adet domates (rendelenmiş)\n• 2 adet yeşil biber (doğranmış)\n• 1 yemek kaşığı domates salçası\n• 1/2 demet maydanoz (kıyılmış)\n• Tuz, karabiber, pul biber, kimyon\n• Kızartmak için: Sıvı yağ\n• 1 çay bardağı sıcak su\n• Üzeri için: Domates dilimleri, biber dilimleri",
        "tarif": "Patlıcanları alacalı soy, halka halka kes. Tuzlu suda beklet. Yıka, kurula, kızgın yağda kızart. Kıymayı kavur, soğanı ekle, pembeleşene kadar kavur. Biberleri ekle, kavur. Salçayı ekle, karıştır. Domatesleri ekle, suyunu çekene kadar pişir. Tuz, baharatlar ve maydanozu ekle, ocaktan al. Fırın kabına bir sıra patlıcan diz, üstüne kıymalı harç, tekrar patlıcan, en üste domates ve biber dilimleri. Sıcak suyu etrafına dök. 180° fırında 20 dakika pişir. Sıcak servis et, yanında pilavla."
    },
    "49": {
        "isim": "Türlü (Etli Sebze Yemeği)",
        "malzeme": "• 300 gr kuşbaşı et\n• 2 adet patates (küp küp)\n• 2 adet havuç (halka halka)\n• 2 adet kabak (halka halka)\n• 2 adet patlıcan (küp küp, tuzlu suda bekletilmiş)\n• 2 adet yeşil biber (doğranmış)\n• 2 adet domates (rendelenmiş)\n• 1 adet kuru soğan (yemeklik doğranmış)\n• 3 diş sarımsak\n• 2 yemek kaşığı sıvı yağ\n• 1 yemek kaşığı domates salçası\n• Tuz, karabiber, kekik, pul biber\n• 2 su bardağı sıcak su",
        "tarif": "Eti tencereye al, suyunu salıp çekene kadar kavur. Sıvı yağ ekle, soğan ve sarımsağı ekle, pembeleşene kadar kavur. Salçayı ekle, karıştır. Havuçları ekle, 5 dakika kavur. Patates ve patlıcanı ekle, 5 dakika kavur. Kabak ve biberleri ekle, 2-3 dakika kavur. Domatesleri ekle, karıştır. Sıcak suyu ekle, tuz ve baharatları ekle. Kaynayınca altını kıs, 30-40 dakika pişir (sebzeler yumuşayana kadar). Sıcak servis et, yanında pilavla. Türlü türlü sebzeler bir arada."
    },
    "50": {
        "isim": "Tandırda Sebzeli Et",
        "malzeme": "• 1 kg kuşbaşı kuzu veya dana eti\n• 3 adet patates (iri küp)\n• 2 adet havuç (iri küp)\n• 2 adet soğan (dörde bölünmüş)\n• 1 baş sarımsak\n• 2 adet domates (dörde bölünmüş)\n• 2 adet yeşil biber\n• 2 yemek kaşığı tereyağı\n• 2 yemek kaşığı zeytinyağı\n• Tuz, karabiber, kekik, biberiye\n• 1 su bardağı sıcak su",
        "tarif": "Eti, sebzeleri, tereyağı, zeytinyağı, tuz ve baharatları bir kasede karıştır. Fırın poşetine veya güvece koy. Ağzını kapat (hamurla veya poşet bağla). Önceden ısıtılmış 160° fırında 2-3 saat pişir (et iyice yumuşayana kadar). Son 30 dakika poşeti aç veya üstü açık pişir (üstü hafif kızarsın). Fırından al, sıcak servis et. Yanında pilav, cacıkla."
    },
    "51": {
        "isim": "Kıymalı Bezelye",
        "malzeme": "• 500 gr bezelye (taze veya dondurulmuş)\n• 300 gr kıyma\n• 1 adet kuru soğan (yemeklik doğranmış)\n• 2 adet havuç (küp küp)\n• 2 diş sarımsak\n• 2 yemek kaşığı sıvı yağ\n• 1 yemek kaşığı tereyağı\n• 1 yemek kaşığı domates salçası\n• 1 su bardağı sıcak su\n• Tuz, karabiber, dereotu",
        "tarif": "Kıymayı sıvı yağda suyunu salıp çekene kadar kavur. Tereyağı ekle. Soğan ve sarımsağı ekle, pembeleşene kadar kavur. Havuçları ekle, 5 dakika kavur. Salçayı ekle, karıştır. Bezelyeleri ekle, 2 dakika kavur. Sıcak suyu ekle, tuz, karabiber ekle. Kısık ateşte 20-25 dakika pişir (bezelyeler yumuşayana kadar). Ocaktan almadan önce kıyılmış dereotu ekle, karıştır. Sıcak servis et, yanında pilavla."
    },
    "52": {
        "isim": "Kıymalı Ispanak",
        "malzeme": "• 1 kg ıspanak (ayıklanmış, yıkanmış, doğranmış)\n• 300 gr kıyma\n• 1 adet kuru soğan (yemeklik doğranmış)\n• 2 diş sarımsak (ince doğranmış)\n• 1 yemek kaşığı domates salçası\n• 1 yemek kaşığı biber salçası\n• 2 yemek kaşığı sıvı yağ\n• 2 yemek kaşığı tereyağı\n• 1 çay bardağı sıcak su\n• Tuz, karabiber, pul biber\n• Üzeri için: Yoğurt, kızdırılmış tereyağı (pul biberli)",
        "tarif": "Ispanakları yıka, ayıkla, irice doğra. Kıymayı sıvı yağda kavur. Tereyağı ekle, soğan ve sarımsağı ekle, pembeleşene kadar kavur. Salçaları ekle, karıştır. Ispanakları ekle, yüksek ateşte suyunu salıp çekene kadar sotele (ıspanaklar ölünce). Sıcak suyu ekle, tuz ve baharatları ekle. Kısık ateşte 10 dakika pişir. Sıcak servis et, üstüne sarımsaklı yoğurt dök, kızdırılmış tereyağı (pul biberli) gezdir. Yanında pilavla."
    },
    "53": {
        "isim": "Kereviz (Zeytinyağlı)",
        "malzeme": "• 2 adet kereviz (orta boy, soyulmuş, küp küp)\n• 2 adet havuç (halka halka)\n• 1 adet kuru soğan (yemeklik doğranmış)\n• 2 diş sarımsak\n• 1 çay bardağı zeytinyağı\n• 1 adet domates (rendelenmiş)\n• 1 yemek kaşığı domates salçası\n• 1 limon suyu\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı şeker\n• 1/2 demet dereotu (kıyılmış)\n• 1,5 su bardağı sıcak su",
        "tarif": "Kerevizleri soy, küp küp kes, limonlu suda bekle (kararmasın). Havuçları halka halka kes. Tencerede zeytinyağını kızdır, soğanı pembeleşene kadar kavur. Sarımsağı ekle, 1 dakika kavur. Havuçları ekle, 5 dakika kavur. Salçayı ekle, karıştır. Domates rendesini ekle, suyunu çekene kadar pişir. Kerevizleri ekle (limonlu sudan süz), karıştır. Sıcak suyu, limon suyunu, tuz, şeker ekle. Kaynayınca altını kıs, 30-35 dakika pişir (kerevizler yumuşayana kadar). Ocaktan al, dereotu ekle, karıştır. Soğuduktan sonra servis et (zeytinyağlılar soğuk yenir)."
    },
    "54": {
        "isim": "Enginar (Zeytinyağlı)",
        "malzeme": "• 4 adet enginar (temizlenmiş, konserve de olabilir)\n• 2 adet havuç (küp küp)\n• 1 adet kuru soğan (yemeklik doğranmış)\n• 1 çay bardağı zeytinyağı\n• 1 yemek kaşığı un\n• 1 limon suyu\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı şeker\n• 1/2 demet dereotu (kıyılmış)\n• 1,5 su bardağı sıcak su",
        "tarif": "Enginarlar tazeyse temizle, limonlu suda bekle (kararmasın). Tencerede zeytinyağını kızdır, soğanı pembeleşene kadar kavur. Havuçları ekle, 5 dakika kavur. Unu ekle, 1 dakika kavur. Sıcak suyu ekle, karıştır (topaklanmasın). Limon suyu, tuz, şeker ekle. Enginarları ekle (sap kısmı alta gelecek şekilde). Kaynayınca altını kıs, 20-25 dakika pişir (enginarlar yumuşayana kadar). Ocaktan al, dereotu ekle. Soğuduktan sonra servis et."
    },
    "55": {
        "isim": "Pırasa (Zeytinyağlı)",
        "malzeme": "• 1 kg pırasa (temizlenmiş, halka halka doğranmış)\n• 2 adet havuç (halka halka)\n• 1 adet kuru soğan (yemeklik doğranmış)\n• 1 çay bardağı zeytinyağı\n• 1 yemek kaşığı pirinç\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı şeker\n• 1 limon suyu\n• 1 su bardağı sıcak su",
        "tarif": "Pırasaları temizle, halka halka kes. Tencerede zeytinyağını kızdır, soğanı pembeleşene kadar kavur. Havuçları ekle, 5 dakika kavur. Pırasaları ekle, 5 dakika kavur (yumuşayana kadar). Yıkanmış pirinci ekle, karıştır. Sıcak suyu, limon suyunu, tuz, şeker ekle. Kaynayınca altını kıs, 20-25 dakika pişir (pırasalar yumuşayana kadar). Sıcak veya ılık servis et."
    },
    "56": {
        "isim": "Karnabahar Kızartması",
        "malzeme": "• 1 adet karnabahar (çiçeklerine ayrılmış)\n• 2 yumurta\n• 1 su bardağı un\n• 1 çay bardağı sıvı yağ (kızartmak için)\n• Tuz, karabiber, pul biber\n• Sos için: 1 kase yoğurt, 2 diş sarımsak (ezilmiş), tuz",
        "tarif": "Karnabahar çiçeklerini tuzlu kaynar suda 5-8 dakika haşla (hafif yumuşasın, çok değil). Süz, soğumaya bırak. Bir kasede yumurtaları çırp, tuz, karabiber, pul biber ekle. Başka bir tabağa un koy. Haşlanmış karnabaharları önce una bulayınca yumurtaya sonra tekrar una bulayınca yumurtaya batır (çifte panerme isteğe bağlı). Kızgın yağda kızart (altın sarısı olana kadar). Kâğıt havluya al, yağını çektir. Sarımsaklı yoğurtla servis et. Harika bir meze veya ana yemek."
    },
    "57": {
        "isim": "Kereviz (Etli)",
        "malzeme": "• 2 adet kereviz\n• 300 gr kuşbaşı et\n• 2 adet havuç (küp küp)\n• 1 adet kuru soğan (yemeklik)\n• 2 diş sarımsak\n• 2 yemek kaşığı tereyağı\n• 1 yemek kaşığı un\n• 1 limon suyu\n• 2 su bardağı sıcak su\n• Tuz, karabiber, dereotu",
        "tarif": "Kerevizleri soy, küp küp kes, limonlu suda bekle. Eti tencereye al, suyunu salıp çekene kadar kavur. Tereyağı ekle, soğan ve sarımsağı ekle, pembeleşene kadar kavur. Havuçları ekle, 5 dakika kavur. Unu ekle, 1 dakika kavur. Sıcak suyu ekle, karıştır. Kerevizleri ekle (limonlu sudan süz), tuz, karabiber ekle. Kaynayınca altını kıs, 30-35 dakika pişir (et ve kerevizler yumuşayana kadar). Ocaktan al, dereotu ekle. Sıcak servis et."
    },
    "58": {
        "isim": "Havuç Tarator",
        "malzeme": "• 4 adet havuç (rendelenmiş)\n• 1 kase yoğurt\n• 2 diş sarımsak (ezilmiş)\n• 2 yemek kaşığı zeytinyağı\n• 1 tatlı kaşığı tuz\n• 1 yemek kaşığı mayonez (isteğe bağlı)\n• 1 yemek kaşığı ceviz içi (iri dövülmüş)\n• Dereotu (süslemek için)",
        "tarif": "Havuçları rendele. Bir tavada zeytinyağını kızdır, havuçları ekle, 5-7 dakika sotele (hafif yumuşasın). Soğumaya bırak. Yoğurt, sarımsak, tuz (ve isteğe bağlı mayonez) karıştır. Soğuyan havuçları yoğurtlu karışıma ekle, karıştır. Servis tabağına al, üstüne ceviz içi ve dereotu serp. Soğuk servis et. Mezelerin şahı."
    },
    "59": {
        "isim": "Şakşuka (Patlıcan-Biber)",
        "malzeme": "• 4 adet patlıcan (küp küp, tuzlu suda bekletilmiş)\n• 4 adet yeşil biber (iri doğranmış)\n• 2 adet domates (rendelenmiş)\n• 4 diş sarımsak (bütün)\n• 1 çay bardağı zeytinyağı\n• 1 yemek kaşığı domates salçası\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı şeker\n• 1 tatlı kaşığı sirke\n• 1/2 demet maydanoz (kıyılmış)",
        "tarif": "Patlıcanları küp küp kes, tuzlu suda beklet. Yıka, kurula, kızgın yağda kızart. Biberleri de kızart (patlıcanlardan sonra). Sarımsakları bütün halde kızart (hafifçe). Tüm kızartılanları havlu kâğıtta yağını çektir. Ayrı bir tavada domates rendesi, salça, tuz, şeker, sirke, biraz zeytinyağı ile sos yap, 5 dakika pişir. Kızarttığın sebzeleri bir kaseye al, üstüne sosu dök, karıştır. Maydanoz ekle. Soğuduktan sonra servis et. Mezelerin kralı."
    },
    "60": {
        "isim": "Atom (Meze)",
        "malzeme": "• 1 kase yoğurt (süzme tercihen)\n• 2 yemek kaşığı acı biber salçası (veya isot)\n• 2 yemek kaşığı tereyağı\n• 1 tatlı kaşığı pul biber\n• 1 tatlı kaşığı nane\n• 1 tatlı kaşığı kekik\n• 1 çay kaşığı karabiber\n• 2 diş sarımsak (ezilmiş)\n• Tuz\n• Üzeri için: Ceviz içi",
        "tarif": "Yoğurdu bir kaseye al, sarımsak ve tuz ekle, karıştır. Bir tavada tereyağını erit, acı biber salçasını (veya isot), pul biber, nane, kekik, karabiber ekle, kızdır. Bu sosu yoğurdun üstüne dök (sıcak sıcak). Üstüne ceviz içi serp. Sıcak sos ve soğuk yoğurt birleşince atom gibi patlar. Ekmeği bandır, ye."
    },
    "61": {
        "isim": "Haydari",
        "malzeme": "• 1 kase süzme yoğurt\n• 2 diş sarımsak (ezilmiş)\n• 1 yemek kaşığı dereotu (kıyılmış)\n• 1 yemek kaşığı nane (kuru)\n• 1 yemek kaşığı zeytinyağı\n• 1 tatlı kaşığı tuz\n• 1 çay kaşığı karabiber\n• 1 yemek kaşığı ceviz içi (iri dövülmüş, isteğe bağlı)\n• Üzeri için: Zeytinyağı, nane",
        "tarif": "Süzme yoğurdu bir kaseye al. Sarımsak, dereotu, nane, zeytinyağı, tuz, karabiber ekle, iyice karıştır. İsteğe bağlı ceviz ekle. Servis tabağına al, üstüne zeytinyağı gezdir, nane serp. Soğuk servis et. Rakının yanına çok yakışır."
    },
    "62": {
        "isim": "Fava",
        "malzeme": "• 2 su bardağı sarı bezelye (veya bakla)\n• 1 adet kuru soğan (bütün, soyulmuş)\n• 1 çay bardağı zeytinyağı\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı şeker\n• 4 su bardağı su\n• Üzeri için: Dereotu, soğan halkası, zeytinyağı, limon suyu",
        "tarif": "Sarı bezelyeleri akşamdan ıslat. Yıka, süz. Tencereye koy, suyunu ekle, soğanı bütün olarak at. Kısık ateşte 1-1,5 saat pişir (bezelyeler iyice yumuşayana kadar, suyunu çekene kadar). Soğanı çıkar. Bezelyeleri blendırdan geçir (püre haline getir). Tuz, şeker, zeytinyağı ekle, karıştır. Kâselere pay et, soğumaya bırak (buzdolabında donacak). Servis ederken ters çevir, üstüne dereotu, soğan halkası, zeytinyağı, limon suyu gezdir. Ege'nin hası."
    },
    "63": {
        "isim": "Acılı Ezme",
        "malzeme": "• 4 adet domates (küp küp, çekirdekleri çıkarılmış)\n• 2 adet yeşil biber (ince doğranmış)\n• 2 adet kırmızı biber (ince doğranmış)\n• 1 adet kuru soğan (ince doğranmış)\n• 2 diş sarımsak (ezilmiş)\n• 1 yemek kaşığı domates salçası\n• 1 yemek kaşığı biber salçası\n• 1 çay bardağı zeytinyağı\n• 1 tatlı kaşığı pul biber\n• 1 tatlı kaşığı isot\n• 1 tatlı kaşığı nar ekşisi\n• 1 limon suyu\n• 1/2 demet maydanoz (kıyılmış)\n• Tuz, karabiber",
        "tarif": "Tüm malzemeleri (salçalar, zeytinyağı, pul biber, isot, nar ekşisi, limon suyu, tuz, karabiber) bir kasede karıştır. Domates, biber, soğan, sarımsak, maydanozu ekle, iyice karıştır. Biraz dinlendir. Soğuk servis et. Kebap yanında, rakı sofrasında şahane."
    },
    "64": {
        "isim": "Baklava (Antep Fıstıklı)",
        "malzeme": "Hamur için: 1 paket baklavalık yufka (40 yaprak), 250 gr tereyağı (eritilmiş), 1 çay bardağı sıvı yağ, 1 su bardağı nişasta (açmak için).\nİçi için: 2 su bardağı Antep fıstığı (iri çekilmiş).\nŞerbet için: 4 su bardağı toz şeker, 4 su bardağı su, 1 tatlı kaşığı limon suyu.",
        "tarif": "Şerbet için: Şeker ve suyu tencereye koy, kaynat. 20 dakika kaynadıktan sonra limon suyunu ekle, 5 dakika daha kaynat, soğumaya bırak. Tereyağı ve sıvı yağı karıştır. Baklava tepsisini yağla. Yufkaları teker teker yağla ve nişasta serperek üst üste koy (her 2-3 yufkada bir yağla). 10 yufka koyunca üstüne fıstık serp. Kalan yufkaları da aynı şekilde yağlayıp üst üste diz. En üst yufkayı da yağla. Baklavayı dilimle (kare veya baklava dilimi şeklinde). Kalan yağı üstüne gezdir. Önceden ısıtılmış 170° fırında üstü kızarana kadar pişir (yaklaşık 30-40 dakika). Fırından çıkan sıcak baklavaya soğuk şerbeti dök (yavaşça, her yerine gelsin). 2-3 saat dinlendir, şerbeti çeksin. Üstüne fıstık serperek servis et."
    },
    "65": {
        "isim": "Şöbiyet",
        "malzeme": "Hamur için: 1 paket baklavalık yufka, 250 gr tereyağı (eritilmiş).\nİçi için: 2 su bardağı süt kaymağı veya labne peyniri, 1 su bardağı ceviz içi (iri dövülmüş).\nŞerbet için: 4 su bardağı şeker, 4 su bardağı su, limon suyu.",
        "tarif": "Şerbeti hazırla (baklavadaki gibi), soğut. Tereyağını erit. Yufkaları tezgaha ser, her katını yağla. 5-6 yufka üst üste gelince, iç malzemesini (kaymak+ceviz) yufkanın bir kenarına boydan boya koy. Rulo yaparak sar. Tepsiye yerleştir. Üstünü yağla. Dilimle. Önceden ısıtılmış 170° fırında kızarana kadar pişir. Sıcak tatlıya soğuk şerbet dök. Dinlendir, servis et. Kaymaklısı ayrı güzel."
    },
    "66": {
        "isim": "Kadayıf (Tel Kadayıf)",
        "malzeme": "• 500 gr tel kadayıf\n• 250 gr tereyağı (eritilmiş)\n• 2 su bardağı ceviz içi (iri dövülmüş)\n• Şerbet için: 4 su bardağı şeker, 4 su bardağı su, limon suyu",
        "tarif": "Şerbeti hazırla, soğut. Kadayıfı geniş bir kaba al, elinle aç (tel tel olsun). Eritilmiş tereyağını kadayıfın üstüne dök, iyice karıştır (her teli yağlanmalı). Yağlanmış tepsiye kadayıfın yarısını yay, üstüne ceviz serp. Kalan kadayıfı cevizlerin üstüne yay, düzelt. Bıçakla istediğin büyüklükte dilimle. Önceden ısıtılmış 170° fırında üstü kızarana kadar pişir (yaklaşık 30-40 dakika). Fırından çıkan sıcak kadayıfa soğuk şerbeti dök. 2 saat dinlendir. Üstüne fıstık serperek servis et."
    },
    "67": {
        "isim": "Künefe",
        "malzeme": "• 500 gr tel kadayıf (taze künefelik)\n• 250 gr künefe peyniri (tuzsuz, dil peyniri veya künefelik özel peynir)\n• 150 gr tereyağı (eritilmiş)\n• 1 yemek kaşığı pekmez (isteğe bağlı, renk için)\n• Şerbet için: 3 su bardağı şeker, 3 su bardağı su, 1 tatlı kaşığı limon suyu\n• Üzeri için: Antep fıstığı tozu, kaymak",
        "tarif": "Şerbeti hazırla (şeker+su kaynat, limon suyu ekle, 10 dakika kaynat, soğut). Kadayıfı ince ince kıy (mutfak robotunda çekebilirsin, tel tel olsun). Eritilmiş tereyağını kadayıfa ekle, iyice karıştır (her tel yağlanmalı). İsteğe bağlı pekmez ekle, karıştır (renk versin). Künefe tepsisi veya küçük tava varsa, altını yağla. Kadayıfın yarısını tepsiye yay, elinle bastır. Peyniri (rendelenmiş veya dilimlenmiş) kadayıfın üstüne yay. Kalan kadayıfı peynirin üstüne yay, bastır. Ocağın üstünde veya fırında pişir (her iki tarafı da kızarsın, altın sarısı olana kadar). Pişen künefenin üstüne soğuk şerbeti dök (her yerine gelsin). Servis ederken üstüne Antep fıstığı tozu serp, yanında kaymakla sıcak servis et."
    },
    "68": {
        "isim": "Güllaç",
        "malzeme": "• 8-10 yaprak güllaç\n• 1 litre süt\n• 2 su bardağı toz şeker\n• 1 su bardağı ceviz içi (iri dövülmüş) veya fındık\n• 1 yemek kaşığı gül suyu (isteğe bağlı)\n• Süslemek için: Nar taneleri, Antep fıstığı, ceviz",
        "tarif": "Süt ve şekeri tencereye koy, şeker eriyene kadar ısıt (kaynatma, ılık olsun). İsteğe bağlı gül suyunu ekle. Güllaç yaprağını tepsiye koy, üzerine ılık sütlü karışımdan 1-2 kepçe dök (yaprak sütü çeksin, yumuşasın). Üstüne ceviz veya fındık serp. İkinci yaprağı koy, yine sütle ıslat, ceviz serp. Tüm yapraklar bitene kadar devam et (en üst yaprağa ceviz serpme). Kalan sütü en üstteki yaprağa da dök. Buzdolabında en az 2 saat dinlendir (sütü iyice çeksin, yumuşasın). Servis ederken dilimle, üstünü nar taneleri, Antep fıstığı, cevizle süsle. Ramazan'ın vazgeçilmezi."
    },
    "69": {
        "isim": "Hamsi Tava",
        "malzeme": "• 1 kg hamsi (temizlenmiş, kılçıkları ayıklanmış)\n• 1 su bardağı mısır unu\n• 1 çay bardağı sıvı yağ (kızartmak için)\n• Tuz, karabiber\n• Üzeri için: Limon dilimleri, soğan halkası, roka\n• Servis için: Limon, soğan, roka",
        "tarif": "Hamsileri yıkayıp süzün, fazla suyunun gitmesi için kağıt havluyla kurulayın. Bir kasede mısır unu, tuz ve karabiberi karıştırın. Hamsileri bu unlu karışıma bulayın, fazla ununu silkeleyin. Geniş bir tavada sıvı yağı kızdırın. Hamsileri tavaya yan yana dizin (balıkların sırt kısmı tavaya değecek şekilde). Altı kızarana kadar pişirin (yaklaşık 3-4 dakika). Dikkatlice çevirin, diğer tarafını da kızartın. Kızaran hamsileri kağıt havlu serili tabağa alın, fazla yağını çektirin. Sıcak sıcak servis edin, yanında bol limon, soğan halkası ve roka ile. Karadeniz'in has lezzeti!"
    },
    "70": {
        "isim": "İzmir Köfte",
        "malzeme": "Köfte için: 500 gr kıyma, 1 adet soğan (rendelenmiş), 2 diş sarımsak (ezilmiş), 1 yumurta, 2 dilim bayat ekmek içi (ufalanmış), 1 tatlı kaşığı tuz, 1 tatlı kaşığı karabiber, 1 tatlı kaşığı kimyon, 1 çay kaşığı karbonat, maydanoz (kıyılmış).\nSosu için: 3 adet domates (rendelenmiş), 2 adet yeşil biber (doğranmış), 2 yemek kaşığı sıvı yağ, 1 yemek kaşığı domates salçası, 1 su bardağı sıcak su, tuz, karabiber, kekik.\nÜzeri için: Domates dilimleri, yeşil biber dilimleri.",
        "tarif": "Köfte malzemelerini (kıyma, rende soğan, sarımsak, yumurta, ekmek içi, tuz, baharatlar, karbonat, maydanoz) geniş bir kaba alın. İyice yoğurun (en az 10 dakika). Köfte harcından ceviz büyüklüğünde parçalar koparıp yuvarlayın ve hafifçe yassıltın. Köfteleri az yağlı tavada veya fırında önceden kızartın (çok pişirmeyin, sadece renk alsın). Fırın kabına kızarmış köfteleri dizin. Sos için: Bir tencerede sıvı yağı kızdırın, biberleri ekleyip kavurun. Rendelenmiş domates ve salçayı ekleyin, suyunu çekene kadar pişirin. Sıcak suyu, tuz ve baharatları ekleyin, kaynatın. Hazırladığınız sosu köftelerin üzerine gezdirin. En üste domates ve biber dilimleri yerleştirin. Önceden ısıtılmış 180° fırında 20-25 dakika pişirin. Sıcak servis edin, yanında pilav ve patates kızartmasıyla. İzmir usulü, şahane!"
    },
    "71": {
        "isim": "Sütlaç (Fırında)",
        "malzeme": "• 1 litre süt\n• 1 su bardağı pirinç\n• 1,5 su bardağı toz şeker\n• 2 yemek kaşığı pirinç unu\n• 1 su bardağı su (pirinç ununu açmak için)\n• 1 paket vanilya\n• Üzeri için: Tarçın",
        "tarif": "Pirinci yıkayıp tencereye alın. Üzerini geçecek kadar su ekleyip pirinçler yumuşayana kadar haşlayın. Haşlanan pirincin suyunu çektirin. Üzerine sütü ve şekeri ekleyin. Karıştırarak kaynamaya bırakın. Ayrı bir kasede pirinç ununu 1 su bardağı su ile açın (topak kalmamalı). Kaynamakta olan sütlü karışıma yavaşça ekleyin ve sürekli karıştırarak koyulaşana kadar pişirin. Ocaktan almadan önce vanilyayı ekleyin, karıştırın. Fırın kaplarına pay edin. Kapları içinde su olan bir fırın tepsisine dizin (bain-marie usulü). 180° fırında üzerleri kızarana kadar (yaklaşık 15-20 dakika) pişirin. Soğuduktan sonra buzdolabında soğutup üzerine tarçın serperek servis edin."
    },
    "72": {
        "isim": "Kıymalı Makarna (Penne) (Beşamel Soslu)",
        "malzeme": "• 1 paket penne makarna\n• 300 gr kıyma\n• 1 adet kuru soğan (küçük doğranmış)\n• 2 diş sarımsak (ezilmiş)\n• 2 yemek kaşığı sıvı yağ\n• 1 yemek kaşığı domates salçası\n• 1 çay kaşığı tuz, karabiber, kekik\n\nBeşamel sos için:\n• 2 yemek kaşığı tereyağı\n• 3 yemek kaşığı un\n• 3 su bardağı süt\n• 1 çay kaşığı tuz, karabiber, muskat rendesi\n• 1 su bardağı rendelenmiş kaşar peyniri",
        "tarif": "Makarnayı bol tuzlu suda haşlayıp süzün. Kıymalı iç harcı için: Tavada sıvı yağı kızdırın, kıymayı ekleyip suyunu salıp çekene kadar kavurun. Soğan ve sarımsağı ekleyip pembeleşene kadar kavurun. Salçayı ekleyip kokusu çıkana kadar kavurun. Tuz ve baharatları ekleyip ocaktan alın. Beşamel sos için: Tereyağını eritin, unu ekleyip kokusu çıkana kadar kavurun. Sütü yavaşça ekleyip topaklanmaması için çırpın. Koyulaşana kadar pişirin. Tuz, karabiber ve muskat rendesini ekleyin. Fırın kabına önce makarnanın yarısını yayın. Üzerine kıymalı harcı dökün. Kalan makarnayı üstüne yayın. Hazırladığınız beşamel sosu her tarafına gelecek şekilde dökün. En üste rendelenmiş kaşar peynirini serpin. Önceden ısıtılmış 200° fırında üzeri kızarana kadar (yaklaşık 20 dakika) pişirin. Sıcak servis edin."
    },
    "73": {
        "isim": "Fırında Etli Ekmek (Ev Usulü)",
        "malzeme": "Hamur için:\n• 3 su bardağı un\n• 1 paket instant maya\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı şeker\n• 1,5 su bardağı ılık su\n• 2 yemek kaşığı zeytinyağı\n\nİç harç için:\n• 300 gr kıyma\n• 2 adet kuru soğan (rendelenmiş, suyu sıkılmış)\n• 2 adet yeşil biber (çok ince doğranmış)\n• 2 adet domates (çok ince doğranmış, çekirdekleri çıkarılmış)\n• 1/2 demet maydanoz (kıyılmış)\n• 1 yemek kaşığı domates salçası\n• 1 yemek kaşığı biber salçası\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı pul biber\n• 1 tatlı kaşığı kimyon\n• 1 çay bardağı sıvı yağ",
        "tarif": "Hamur malzemelerini yoğurarak ele yapışmayan yumuşak bir hamur elde edin. Üzerini kapatıp 30 dakika mayalanmaya bırakın. İç harç için tüm malzemeleri (kıyma, soğan, biber, domates, maydanoz, salçalar, baharatlar, sıvı yağ) geniş bir kapta iyice yoğurun. Mayalanan hamurdan mandalina büyüklüğünde bezeler koparın. Unlu tezgahta merdane veya oklava ile çok ince olmayan, yuvarlak veya uzun şekiller açın. Açtığınız hamurun üzerine iç harçtan yayın (kenarlara gelmesin). Yağlı kağıt serili fırın tepsisine dizin. Önceden ısıtılmış 220° fırında kenarları ve altı kızarana kadar (yaklaşık 15-20 dakika) pişirin. Sıcak sıcak servis edin."
    },
    "74": {
        "isim": "Çiğ Köfte (Etli - Ev Usulü)",
        "malzeme": "• 300 gr yağsız dana kıyma (çiğ köftelik, çift çekim)\n• 2 su bardağı esmer bulgur (çiğ köftelik ince bulgur)\n• 1 yemek kaşığı biber salçası\n• 1 yemek kaşığı domates salçası\n• 1 yemek kaşığı isot (kırmızı pul biber, tatlı-acı karışık)\n• 1 yemek kaşığı tatlı toz kırmızı biber\n• 1 tatlı kaşığı kimyon\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı tuz\n• 1 adet kuru soğan (rendelenmiş, suyu sıkılmış)\n• 3 diş sarımsak (ezilmiş)\n• 1 çay bardağı zeytinyağı\n• 2 yemek kaşığı nar ekşisi\n• 1 çay bardağı sıcak su (bulguru ıslatmak için)\n• 1/2 demet taze soğan (ince kıyılmış)\n• 1/2 demet maydanoz (ince kıyılmış)",
        "tarif": "İnce bulguru geniş bir leğene alın. Üzerine isotu serpin. Sıcak suyu gezdirip bulgurların şişmesi için 10 dakika bekletin. Şişen bulgura rendelenmiş soğan, sarımsak, salçalar, tuz ve tüm baharatları ekleyin. Kıymayı da ekleyip en az 30-40 dakika yoğurun (elinizle iyice özleşene kadar). Yoğurma işlemi sırasında ara sıra elinizi ıslatın. Zeytinyağı ve nar ekşisini ekleyip yoğurmaya devam edin. En son ince kıyılmış taze soğan ve maydanozu ekleyip karıştırın. Ceviz büyüklüğünde parçalar koparıp sıkarak şekil verin. Marul yapraklarıyla servis edin, üzerine limon sıkın."
    },
    "75": {
        "isim": "Mercimek Köftesi",
        "malzeme": "• 2 su bardağı kırmızı mercimek\n• 1 su bardağı ince bulgur\n• 1 adet kuru soğan (ince doğranmış)\n• 2 yemek kaşığı sıvı yağ\n• 1 yemek kaşığı domates salçası\n• 1 yemek kaşığı biber salçası\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı kimyon\n• 1 tatlı kaşığı pul biber\n• 1/2 demet maydanoz (kıyılmış)\n• 1/2 demet taze soğan (kıyılmış)\n• 1 su bardağı su (mercimek haşlamak için)",
        "tarif": "Mercimekleri yıkayıp tencereye alın, üzerine 1 su bardağı su ekleyip mercimekler suyunu çekene kadar pişirin. Pişen mercimekler sıcakken ince bulguru üzerine ekleyin, karıştırın ve tencerenin kapağını kapatıp 15-20 dakika bulgurların şişmesini bekleyin. Ayrı bir tavada sıvı yağı kızdırın, soğanı pembeleşene kadar kavurun. Salçaları ekleyip kokusu çıkana kadar kavurun. Bu karışımı mercimekli bulgura ekleyin. Tuz ve baharatları da ekleyip güzelce yoğurun (macun kıvamına gelene kadar). En son ince kıyılmış maydanoz ve taze soğanı ekleyip karıştırın. Cevizden biraz küçük parçalar koparıp sıkarak şekil verin. Marul yapraklarıyla servis edin."
    },
    "76": {
        "isim": "Zeytinyağlı Pırasa",
        "malzeme": "• 1 kg pırasa (temizlenmiş, halka halka doğranmış)\n• 2 adet havuç (halka halka doğranmış)\n• 1 adet kuru soğan (yemeklik doğranmış)\n• 1 çay bardağı zeytinyağı\n• 1 yemek kaşığı pirinç\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı toz şeker\n• 1 limon suyu\n• 1 su bardağı sıcak su",
        "tarif": "Pırasaları temizleyip halka halka doğrayın. Havuçları da halka halka doğrayın. Tencerede zeytinyağını kızdırın, soğanı pembeleşene kadar kavurun. Havuçları ekleyip 5 dakika kavurun. Pırasaları ekleyip 5 dakika daha kavurun. Yıkanmış pirinci ekleyip karıştırın. Sıcak suyu, limon suyunu, tuz ve şekeri ekleyin. Kaynamaya başlayınca altını kısın, kapağını kapatıp 20-25 dakika pişirin (pırasalar yumuşayana kadar). Ilık veya soğuk servis edin."
    },
    "77": {
        "isim": "Fırında Somon (Sebzeli)",
        "malzeme": "• 4 dilim somon fileto (derili)\n• 2 adet patates (halka dilim)\n• 2 adet havuç (halka dilim)\n• 1 adet kabak (halka dilim)\n• 1 adet kırmızı soğan (halka dilim)\n• 2 diş sarımsak (ezilmiş)\n• 3 yemek kaşığı zeytinyağı\n• 1 limon suyu\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı kekik\n• 1 tatlı kaşığı biberiye\n• Dereotu (süslemek için)",
        "tarif": "Somon dilimlerini yıkayıp kağıt havluyla kurulayın. Bir kasede zeytinyağı, limon suyu, ezilmiş sarımsak, tuz, karabiber, kekik ve biberiyeyi karıştırın. Somonları bu karışıma bulayıp 30 dakika marine edin. Patates, havuç, kabak ve soğanı geniş bir fırın kabına yayın. Üzerine tuz, karabiber, kekik ve zeytinyağı gezdirin. Önceden ısıtılmış 200° fırında sebzeler yarı pişene kadar (yaklaşık 15 dakika) pişirin. Fırın kabını çıkarın, marine edilmiş somon dilimlerini sebzelerin üzerine derili kısmı alta gelecek şekilde yerleştirin. Tekrar fırına verip 15-20 dakika daha (somonun kalınlığına göre) pişirin. Fırından çıkarınca üzerine taze dereotu serpip sıcak servis edin."
    },
    "78": {
        "isim": "Mantarlı Tavuk Sote",
        "malzeme": "• 500 gr tavuk göğsü (kuşbaşı doğranmış)\n• 300 gr kültür mantarı (temizlenmiş, dörde bölünmüş)\n• 1 adet kuru soğan (yemeklik doğranmış)\n• 2 diş sarımsak (ince doğranmış)\n• 2 yemek kaşığı tereyağı\n• 2 yemek kaşığı sıvı yağ\n• 1 çay bardağı sıcak su veya tavuk suyu\n• 1/2 su bardağı krema\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı kekik\n• 1 yemek kaşığı soya sosu (isteğe bağlı)\n• Maydanoz (kıyılmış)",
        "tarif": "Tavukları sıvı yağda suyunu salıp çekene kadar kavurun. Tereyağını ekleyin. Soğan ve sarımsağı ekleyip pembeleşene kadar kavurun. Mantarları ekleyip suyunu salıp çekene kadar yüksek ateşte soteleyin. Tuz, karabiber, kekik ve isteğe bağlı soya sosunu ekleyin. Sıcak suyu ekleyip 5 dakika pişirin. Kremayı ekleyip karıştırın, 2-3 dakika daha pişirin. Ocaktan almadan önce kıyılmış maydanoz ekleyin. Sıcak servis edin, yanında pilav veya makarnayla."
    },
    "79": {
        "isim": "Vişneli Yahni (Etli)",
        "malzeme": "• 500 gr kuşbaşı dana eti (yağsız)\n• 2 yemek kaşığı tereyağı\n• 1 adet kuru soğan (yemeklik doğranmış)\n• 2 diş sarımsak\n• 2 yemek kaşığı domates salçası\n• 400 gr dondurulmuş vişne (çekirdeksiz)\n• 1 tatlı kaşığı tuz\n• 1 tatlı kaşığı karabiber\n• 1 tatlı kaşığı yenibahar\n• 1 çubuk tarçın\n• 2 su bardağı sıcak su",
        "tarif": "Etleri tencereye alın, suyunu salıp çekene kadar kavurun. Tereyağını ekleyin. Soğan ve sarımsağı ekleyip pembeleşene kadar kavurun. Salçayı ekleyip kokusu çıkana kadar kavurun. Tuz, karabiber, yenibahar ve tarçını ekleyin. Sıcak suyu ekleyip etler yumuşayana kadar (yaklaşık 1-1,5 saat) pişirin. Dondurulmuş vişneleri ekleyip 15 dakika daha pişirin (vişneler dağılmasın hafif diri kalsın). Sıcak servis edin, yanında pilavla. Etin yanında vişnenin ekşi-tatlı lezzeti harika."
    },
    "80": {
        "isim": "Şekerpare (Tatlı)",
        "malzeme": "Hamur için:\n• 125 gr tereyağı (oda sıcaklığında)\n• 1 çay bardağı sıvı yağ\n• 1 yumurta\n• 1 su bardağı irmik\n• 1 paket kabartma tozu\n• 1 paket vanilya\n• 2,5 su bardağı un (kontrollü ekleyin)\n• 1 çay bardağı toz şeker\n\nŞerbet için:\n• 3 su bardağı toz şeker\n• 3,5 su bardağı su\n• 1 tatlı kaşığı limon suyu\n\nÜzeri için:\n• 1 yumurta sarısı\n• Fındık veya Antep fıstığı",
        "tarif": "Şerbet için: Şeker ve suyu tencereye alın, kaynatın. 15 dakika kaynadıktan sonra limon suyunu ekleyip 5 dakika daha kaynatın. Şerbeti soğumaya bırakın. Hamur için: Tereyağı, sıvı yağ, yumurta, şeker, irmik, kabartma tozu ve vanilyayı karıştırın. Unu yavaş yavaş ekleyerek ele yapışmayan yumuşak bir hamur yoğurun. Hamurdan cevizden biraz büyük parçalar koparın, yuvarlayın ve hafifçe yassıltın. Yağlanmış fırın tepsisine aralıklı olarak dizin. Üzerlerine yumurta sarısı sürün, ortalarına birer fındık veya Antep fıstığı batırın. Önceden ısıtılmış 180° fırında üzerleri kızarana kadar (yaklaşık 25-30 dakika) pişirin. Fırından çıkan sıcak şekerparelerin üzerine soğuk şerbeti gezdirin (her yerine gelsin). Şerbeti çekmesi için 2-3 saat dinlendirip servis edin."
    }
}
# ==================== YAPAY ZEKA ====================
DEEPSEEK_API_KEY = "sk-d4751a85b6d548dfb01843b765850cec"
DEEPSEEK_API_URL = "https://api.deepseek.com/v1/chat/completions"

# ==================== QUIZ SESSIONS ====================
user_sessions = {}
sessions = {}
active_quizzes = {}

# ==================== QUIZ FORMATLAMA FONKSİYONLARI ====================
def format_result_line(name, correct, wrong, empty, net):
    return f"👤 {name}: {correct} D  {wrong} Y  {empty} B  {net:.2f} NET"

def format_detailed_result(name, correct, wrong, empty, net):
    return (f"📊 *{name}* sonuçların:\n\n"
            f"✅ Doğru: {correct}\n"
            f"❌ Yanlış: {wrong}\n"
            f"⚪ Boş: {empty}\n"
            f"📈 Net: {net:.2f}")

def format_history_line(date, name, correct, wrong, empty, net):
    short_date = date[5:10] if len(date) >= 10 else date
    return f"📅 {short_date} | {name}\n↳ {correct} D  {wrong} Y  {empty} B  {net:.2f} NET"

def create_option_keyboard(owner_id, q_no, selected=None):
    markup = types.InlineKeyboardMarkup(row_width=5)
    buttons = []
    for opt in ['A', 'B', 'C', 'D', 'E']:
        text = f"{opt} ✅" if selected == opt else opt
        buttons.append(types.InlineKeyboardButton(text, callback_data=f"ans_{owner_id}_{q_no}_{opt}"))
    markup.add(*buttons)
    return markup

def create_start_keyboard():
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(
        types.InlineKeyboardButton("🚀 BAŞLAT", callback_data="start_quiz_now")
    )
    return markup

# ==================== ANA BAŞLANGIÇ KOMUTLARI ====================
@bot.message_handler(commands=['baslastabil'])
def baslat_stabil(message):
    """StabilBey bot komutlarını başlat"""
    menu = (
        "🤖 *STABİLBEY BOT AKTİF!*\n\n"
        "🎓 SINAV TAKVİMİ\n"
        "/sayac - KPSS Lisans\n"
        "/sayactum - 2026 Tüm Sınavlar\n\n"
        "📊 KPSS ANALİZİ\n"
        "/net - P3+Hemşirelik sıra\n\n"
        "🧠 YAPAY ZEKA\n"
        "/ai (SORU) veya Bir mesajı yanıtla /ai yaz\n\n"
        "💰 EKONOMİ\n"
        "/kur /altin /gumus\n\n"
        "🕌 RAMAZAN\n"
        "/iftar /sahur /namaz [il ilçe]\n\n"
        "🍳 STABİLİN MUTFAĞI\n"
        "/yemeklist - Tüm yemekler\n"
        "/yemek1.../yemek80 - Tarifler\n\n"
        "🎮 ÖNERİ, EĞLENCE\n"
        "/soz /siir /zeka /dogru /cesaret\n"
        "/dizi /film /zarat /yazitura /tkm\n"
        "Lingo: /katil /basla /durdur\n\n"
        "🔧 YÖNETİM\n"
        "/kapa /ac (Yetkili)"
    )
    bot.reply_to(message, menu, parse_mode='Markdown')

@bot.message_handler(commands=['baslaquiz'])
def baslat_quiz(message):
    """Quiz bot komutlarını başlat"""
    menu = (
        "📝 *QUIZ BOT AKTİF!*\n\n"
        "📝 *TEST OLUŞTUR:*\n"
        "/newquiz - Yeni test oluştur\n"
        "/testlerim - Testlerini yönet (düzenle, sil, başlat)\n"
        "/gecmis - Geçmiş sonuçların\n\n"
        "👥 *GRUP KOMUTLARI:*\n"
        "/startquiz - Testi başlat\n"
        "/dur - Testi bitir ve sonuçları göster\n"
        "/sonuc - Anlık sonuçlar\n"
        "/iptal - Testi iptal et\n\n"
        "ℹ️ *4 YANLIŞ 1 DOĞRUYU GÖTÜRÜR*"
    )
    bot.reply_to(message, menu, parse_mode='Markdown')

# ==================== STABİLBEY KOMUTLARI ====================
@bot.message_handler(commands=["kapa"])
def kapa(message):
    if message.from_user.id == YETKILI:
        try:
            komut = message.text.split()[1]
            kapali_komutlar.append(komut)
            bot.reply_to(message, f"{komut} kapandı")
        except:
            bot.reply_to(message, "Komut adı yaz")

@bot.message_handler(commands=["ac"])
def ac(message):
    if message.from_user.id == YETKILI:
        try:
            komut = message.text.split()[1]
            if komut in kapali_komutlar:
                kapali_komutlar.remove(komut)
                bot.reply_to(message, f"{komut} açıldı")
        except:
            bot.reply_to(message, "Komut adı yaz")

@bot.message_handler(commands=["dizi"])
def get_dizi(message):
    if "dizi" in kapali_komutlar: return
    secim = random.choice(dizi_arsivi)
    bot.reply_to(message, f"📺{secim}\n🍿 Keyifli seyirler!")

@bot.message_handler(commands=["film"])
def get_film(message):
    if "film" in kapali_komutlar: return
    secim = random.choice(film_arsivi)
    bot.reply_to(message, f"🎥{secim}\n🍿 Patlamış mısırını hazırla!")

@bot.message_handler(commands=["kur"])
def kur(message):
    if "kur" in kapali_komutlar: return
    bot.send_chat_action(message.chat.id, 'typing')
    d_a, d_s = veri_al_piyasa("USDTRY=X", makas=MAKAS_DOVIZ)
    e_a, e_s = veri_al_piyasa("EURTRY=X", makas=MAKAS_DOVIZ)
    g_a, g_s = veri_al_piyasa("GBPTRY=X", makas=MAKAS_DOVIZ)
    
    msg = (
        "📊 ANLIK SERBEST PİYASA\n"
        f"💵 Dolar: Alış {d_a} ₺ | Satış {d_s} ₺\n"
        f"🇪🇺 Euro: Alış {e_a} ₺ | Satış {e_s} ₺\n"
        f"💷 Sterlin: Alış {g_a} ₺ | Satış {g_s} ₺\n"
        "────────────────\n"
        f"💱 Makas: Dolar %{round((d_s/d_a-1)*100, 2)}"
    )
    bot.reply_to(message, msg)

@bot.message_handler(commands=["altin"])
def altin(message):
    if "altin" in kapali_komutlar: return
    a, s = veri_al_piyasa("GC=F", makas=MAKAS_ALTIN)
    bot.reply_to(message, f"🥇 GRAM ALTIN\n💰 Alış: {a} ₺\n🏷️ Satış: {s} ₺\n📊 Makas: {round((s/a-1)*100, 2)}%{DISCLAIMER}")

@bot.message_handler(commands=["gumus"])
def gumus(message):
    if "gumus" in kapali_komutlar: return
    a, s = veri_al_piyasa("SI=F", makas=MAKAS_GUMUS)
    bot.reply_to(message, f"🥈 GÜMÜŞ GRAM\n💰 Alış: {a} ₺\n🏷️ Satış: {s} ₺\n📊 Makas: {round((s/a-1)*100, 2)}%{DISCLAIMER}")

@bot.message_handler(commands=["iftar", "sahur"])
def ramazan(message):
    if "iftar" in kapali_komutlar or "sahur" in kapali_komutlar: 
        return
    
    chat_id = message.chat.id
    user_id = message.from_user.id
    p = message.text.split()
    cmd = p[0][1:]

    il = None
    ilce = None

    if len(p) >= 2:
        il = p[1]
        ilce = " ".join(p[2:]) if len(p) > 2 else None
        konum_kaydet(user_id, il, ilce)
    else:
        kayitli_konum = konum_oku(user_id)
        if kayitli_konum:
            il = kayitli_konum["il"]
            ilce = kayitli_konum["ilce"]
        else:
            bot.reply_to(
                message,
                "/iftar İl  /iftar İl İlçe\n"
                "Örn: /iftar Konya Beyşehir\n"
                "Bir kere yazdıktan sonra daha sonra sadece /iftar yazman yeterli."
            )
            return

    t = get_prayer_times_tr(il, ilce)
    if not t:
        bot.reply_to(message, "❌ İl / ilçe bulunamadı.")
        konum_sil(user_id)
        return

    now = datetime.now(TR_TZ)

    iftar_h, iftar_m = map(int, t["aksam"].split(":"))
    sahur_h, sahur_m = map(int, t["imsak"].split(":"))

    iftar_time = now.replace(hour=iftar_h, minute=iftar_m, second=0, microsecond=0)
    sahur_time = now.replace(hour=sahur_h, minute=sahur_m, second=0, microsecond=0)
    if sahur_time <= now:
        sahur_time += timedelta(days=1)

    if cmd == "iftar" and now > iftar_time:
        kalan = sahur_time - now
        bot.reply_to(
            message,
            f"📍 {il.upper()}" + (f" / {ilce.upper()}" if ilce else "") + "\n"
            "🕌 İftar vakti geçti\n"
            f"🌙 Sahura kalan: {kalan.days*24 + kalan.seconds//3600} saat "
            f"{(kalan.seconds % 3600)//60} dakika"
        )
        return

    vakit = t["aksam"] if cmd == "iftar" else t["imsak"]
    label = "İftar (Akşam)" if cmd == "iftar" else "Sahur (İmsak)"

    bot.reply_to(
        message,
        f"📍 {il.upper()}" + (f" / {ilce.upper()}" if ilce else "") + "\n"
        f"🕌 {label}: {vakit}\n"
        f"⏳ Kalan: {kalan_vakit(vakit)}"
    )

@bot.message_handler(commands=["namaz"])
def namaz(message):
    if "namaz" in kapali_komutlar: 
        return
    
    chat_id = message.chat.id
    user_id = message.from_user.id
    p = message.text.split()

    il = None
    ilce = None

    if len(p) >= 2:
        il = p[1]
        ilce = " ".join(p[2:]) if len(p) > 2 else None
        konum_kaydet(user_id, il, ilce)
    else:
        kayitli_konum = konum_oku(user_id)
        if kayitli_konum:
            il = kayitli_konum["il"]
            ilce = kayitli_konum["ilce"]
        else:
            bot.reply_to(
                message,
                "/namaz İl  /namaz İl İlçe\n"
                "Örn: /namaz Konya Beyşehir\n"
                "Bir kere yazdıktan sonra daha sonra sadece /namaz yazman yeterli."
            )
            return

    t = get_prayer_times_tr(il, ilce)
    if not t:
        bot.reply_to(message, "❌ İl / ilçe bulunamadı.")
        konum_sil(user_id)
        return

    bot.reply_to(
        message,
        f"📍 {il.upper()}" + (f" / {ilce.upper()}" if ilce else "") + "\n"
        f"🌅 İmsak: {t['imsak']}\n"
        f"☀️ Güneş: {t['gunes']}\n"
        f"🕛 Öğle: {t['ogle']}\n"
        f"🌇 İkindi: {t['ikindi']}\n"
        f"🌙 Akşam: {t['aksam']}\n"
        f"🌌 Yatsı: {t['yatsi']}"
    )

@bot.message_handler(commands=["sayac"])
def sayac(message):
    if "sayac" in kapali_komutlar: return
    s = "KPSS Lisans (GK-GY)"
    now = datetime.now(TR_TZ)
    diff = tum_sinavlar[s] - now
    bot.reply_to(message, f"🎓 {s}\n🗓️ Tarih: 06.09.2026\n⏳ Kalan: {diff.days} gün {diff.seconds // 3600} saat StabilBey başarılar diler")

@bot.message_handler(commands=["sayactum"])
def sayactum(message):
    if "sayactum" in kapali_komutlar: return
    txt = "📚 2026 ÖSYM SINAV TAKVİMİ\n"
    for s, z in sorted(tum_sinavlar.items(), key=lambda x: x[1]):
        diff = z - datetime.now(TR_TZ)
        if diff.total_seconds() > 0:
            txt += f"🔸 {s} (⏳ {diff.days} Gün)\n"
    bot.reply_to(message, txt)

@bot.message_handler(commands=["zeka"])
def get_zeka(message):
    if "zeka" in kapali_komutlar: return
    q = random.choice(zeka_sorulari)
    bot.reply_to(message, f"🧠 SORU: {q['s']}\n\n💡 Cevap: ||{q['c']}||", parse_mode="MarkdownV2")

@bot.message_handler(commands=["dogru"])
def get_dogru(message):
    if "dogru" in kapali_komutlar: return
    bot.reply_to(message, f"🤔 DOĞRULUK:\n{random.choice(dogruluk_sorulari)}")

@bot.message_handler(commands=["cesaret"])
def get_cesaret(message):
    if "cesaret" in kapali_komutlar: return
    bot.reply_to(message, f"🔥 CESARET:\n{random.choice(cesaret_gorevleri)}")

@bot.message_handler(commands=["tkm"])
def tkm(message):
    if "tkm" in kapali_komutlar: return
    ops = ["Taş", "Kağıt", "Makas"]
    p = message.text.split()
    if len(p)<2: bot.reply_to(message, "⚠️Seç la Örn: /tkm Kağıt"); return
    u = p[1].capitalize()
    if u not in ops: bot.reply_to(message, "❌ Taş, Kağıt veya Makas"); return
    b = random.choice(ops)
    res = "Berabere"
    if (u=="Taş" and b=="Makas") or (u=="Kağıt" and b=="Taş") or (u=="Makas" and b=="Kağıt"): res = "Sen Kazandın! 🎉"
    elif u != b: res = "Ben Kazandım eheheh😎"
    bot.reply_to(message, f"👤 Senin Seçimin: {u}\n🤖 Benim Seçimim: {b}\n\n📢 {res}")

@bot.message_handler(commands=["soz"])
def get_soz(message):
    if "soz" in kapali_komutlar: return
    bot.reply_to(message, f"💬 {random.choice(sozler)}")

@bot.message_handler(commands=["siir"])
def get_siir(message):
    if "siir" in kapali_komutlar: return
    bot.reply_to(message, random.choice(siirler))

@bot.message_handler(commands=["zarat"])
def zarat(message):
    if "zarat" in kapali_komutlar: return
    bot.reply_to(message, f"🎲 Zar: {random.randint(1, 6)}")

@bot.message_handler(commands=["yazitura"])
def yazitura(message):
    if "yazitura" in kapali_komutlar: return
    bot.reply_to(message, f"🪙 Sonuç: {random.choice(['YAZI', 'TURA'])}")

# ==================== LINGO KOMUTLARI ====================
@bot.message_handler(commands=['katil'])
def join(message):
    if "katil" in kapali_komutlar: return
    chat_id = message.chat.id
    user = message.from_user
    if chat_id not in game_sessions: 
        game_sessions[chat_id] = LingoGame(chat_id)
    game = game_sessions[chat_id]
    if user.id not in game.players:
        game.players.add(user.id)
        game.player_names[user.id] = user.first_name
        game.scores[user.id] = 0
        bot.reply_to(message, f"✅ {user.first_name} katıldı.Başlamak için /basla")

@bot.message_handler(commands=['basla'])
def start_game(message):
    if "basla" in kapali_komutlar: return
    chat_id = message.chat.id
    game = game_sessions.get(chat_id)
    if not game or not game.players:
        bot.reply_to(message, "Önce /katil diyerek oyuna katıl la")
        return
    if not game.active:
        game.active = True
        next_round(chat_id)

@bot.message_handler(commands=['durdur', 'bitir', 'stop'])
def stop_game(message):
    if "durdur" in kapali_komutlar: return
    chat_id = message.chat.id
    game = game_sessions.get(chat_id)
    if game and game.active:
        game.active = False
        game.stop_timer = True
        bot.send_message(chat_id, "🛑OYUN DURDU!\n" + game.get_final_scores(), parse_mode="Markdown")
        game_sessions.pop(chat_id, None)

# ==================== KPSS PUAN HESAPLAMA ====================
@bot.message_handler(commands=["net", "puan", "kpss"])
def kpss_hemsirelik_komut(message):
    if "net" in kapali_komutlar: return
    try:
        args = message.text.split()[1:]
        
        if len(args) == 0:
            yanit = (
                "📊 KPSS P3 + HEMŞİRELİK SIRALAMA\n"
                "/net gy_net gk_net veya\n" 
                "/net gy_d gy_y gk_d gk_y\n" 
                "💡2024 KPSS ve Hemşirelik verilerine dayalıdır."
            )
            bot.reply_to(message, yanit)
            
        elif len(args) == 2:
            gy_net = float(args[0].replace(',', '.'))
            gk_net = float(args[1].replace(',', '.'))
            puan = kpss_puan_hesapla(gy_net, gk_net)
            sira = puana_gore_hemsirelik_sirasi(puan)
            
            if puan >= 95:
                emoji, yorum = "🏆", "Müthiş! İlk 50 hayal değil!"
            elif puan >= 90:
                emoji, yorum = "⭐", "Çok iyi! İlk 500 garantili!"
            elif puan >= 85:
                emoji, yorum = "📈", "Güzel! İyi bir sıralama bekliyor."
            elif puan >= 80:
                emoji, yorum = "📊", "Fena değil, biraz daha çalışma lazım."
            elif puan >= 75:
                emoji, yorum = "📝", "İdare eder, daha iyisi mümkün."
            elif puan >= 70:
                emoji, yorum = "📚", "Orta seviye, çalışmaya devam!"
            else:
                emoji, yorum = "💪", "Daha çok çalışmalısın!"
            
            yanit = (
                f"{emoji} KPSS P3 + HEMŞİRELİK RAPORU {emoji}\n"
                f"• Genel Yetenek Net: {gy_net}\n"
                f"• Genel Kültür Net: {gk_net}\n"
                f"🎯 KPSS P3 PUANI: {puan}\n"
                f"🏥 HEMŞİRELİK TAHMİNİ:\n"
                f"• Tahmini Sıralama: {sira}\n"
                f"• {yorum}\n"
                f"⚠️ 2024 verilerine dayalı tahmindir."
            )
            bot.reply_to(message, yanit)
            
        elif len(args) == 4:
            gy_d = float(args[0].replace(',', '.'))
            gy_y = float(args[1].replace(',', '.'))
            gk_d = float(args[2].replace(',', '.'))
            gk_y = float(args[3].replace(',', '.'))
            
            gy_net = gy_d - (gy_y / 4)
            gk_net = gk_d - (gk_y / 4)
            
            puan = kpss_puan_hesapla(gy_net, gk_net)
            sira = puana_gore_hemsirelik_sirasi(puan)
            
            if puan >= 95:
                emoji, yorum = "🏆", "Müthiş! İlk 50 hayal değil!"
            elif puan >= 90:
                emoji, yorum = "⭐", "Çok iyi! İlk 500 garantili!"
            elif puan >= 85:
                emoji, yorum = "📈", "Güzel! İyi bir sıralama bekliyor."
            elif puan >= 80:
                emoji, yorum = "📊", "Fena değil, biraz daha çalışma lazım."
            elif puan >= 75:
                emoji, yorum = "📝", "İdare eder, daha iyisi mümkün."
            elif puan >= 70:
                emoji, yorum = "📚", "Orta seviye, çalışmaya devam!"
            else:
                emoji, yorum = "💪", "Daha çok çalışmalısın!"
            
            yanit = (
                f"{emoji} KPSS P3 + HEMŞİRELİK RAPORU {emoji}\n"
                f"•Genel Yetenek: {gy_d:.0f} Doğru, {gy_y:.0f} Yanlış → Net: {gy_net:.2f}\n"
                f"•Genel Kültür: {gk_d:.0f} Doğru, {gk_y:.0f} Yanlış → Net: {gk_net:.2f}\n"
                f"🎯 KPSS P3 PUANI: {puan}\n"
                f"•HEMŞİRELİK Tahmini Sıralama: {sira}\n"
                f"•{yorum}\n"
            )
            bot.reply_to(message, yanit)
            
        else:
            yanit = (
                "❌Yanlış yazıyon la\n"         
                "/net gy_net gk_net veya\n" 
                "/net gy_d gy_y gk_d gk_y\n"
            )
            bot.reply_to(message, yanit)
        
    except (ValueError, IndexError) as e:
        bot.reply_to(
            message, 
            "❌ Hatalı la. Sayıları kontrol et.\n"
            "Örn: /net 35 40 veya /net 45 5 50 10"
        )

# ==================== YEMEK TARİFLERİ ====================
@bot.message_handler(commands=["yemeklist", "yemekliste"])
def yemek_listesi(message):
    if "yemeklist" in kapali_komutlar: return
    liste = "🍳 **STABİLBEY'İN MUTFAĞI** 🍳\n\n"
    liste += "📋 YEMEK LİSTESİ:\n"
    for num, yemek in yemek_tarifleri.items():
        liste += f"/yemek{num} - {yemek['isim']}\n"
    liste += "\nDetaylı tarif için /yemek1, /yemek2 vb. yazabilirsin."
    bot.reply_to(message, liste, parse_mode="Markdown")

@bot.message_handler(commands=["yemek1", "yemek2", "yemek3", "yemek4", "yemek5", "yemek6", "yemek7", "yemek8", "yemek9", "yemek10",
                               "yemek11", "yemek12", "yemek13", "yemek14", "yemek15", "yemek16", "yemek17", "yemek18", "yemek19", "yemek20",
                               "yemek21", "yemek22", "yemek23", "yemek24", "yemek25", "yemek26", "yemek27", "yemek28", "yemek29", "yemek30",
                               "yemek31", "yemek32", "yemek33", "yemek34", "yemek35", "yemek36", "yemek37", "yemek38", "yemek39", "yemek40",
                               "yemek41", "yemek42", "yemek43", "yemek44", "yemek45", "yemek46", "yemek47", "yemek48", "yemek49", "yemek50",
                               "yemek51", "yemek52", "yemek53", "yemek54", "yemek55", "yemek56", "yemek57", "yemek58", "yemek59", "yemek60",
                               "yemek61", "yemek62", "yemek63", "yemek64", "yemek65", "yemek66", "yemek67", "yemek68", "yemek69", "yemek70",
                               "yemek71", "yemek72", "yemek73", "yemek74", "yemek75", "yemek76", "yemek77", "yemek78", "yemek79", "yemek80"])

def yemek_tarifi_goster(message):
    if "yemek" in kapali_komutlar: return
    try:
        komut = message.text.split()[0][1:]
        numara = komut.replace("yemek", "")
        
        if numara in yemek_tarifleri:
            yemek = yemek_tarifleri[numara]
            tarif = f"🍽️ **{yemek['isim']}**\n"
            tarif += f"📝 **MALZEMELER:**\n{yemek['malzeme']}\n\n"
            tarif += f"👨‍🍳 **TARİF:**\n{yemek['tarif']}\n"
            tarif += f"👨‍🍳 StabilBey'in mutfağından. Afiyet olsun"
            bot.reply_to(message, tarif, parse_mode="Markdown")
        else:
            bot.reply_to(message, f"❌ {numara} numaralı yemek bulunamadı. /yemeklist ile listeyi görebilirsin.")
    except Exception as e:
        bot.reply_to(message, "❌ Bir hata oluştu. Lütfen /yemeklist ile listeyi kontrol et.")

# ==================== YAPAY ZEKA ====================
@bot.message_handler(commands=['ai'])
def ai_sor(message):
    if "ai" in kapali_komutlar:
        return

    if message.reply_to_message:
        soru = message.reply_to_message.text
        if not soru:
            bot.reply_to(message, "❌ Mesaj yok.")
            return
        
        bot.send_chat_action(message.chat.id, 'typing')
        
        try:
            headers = {
                "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
                "Content-Type": "application/json"
            }
            
            data = {
                "model": "deepseek-chat",
                "messages": [
                    {"role": "system", "content": "Sade ve anlaşılır cevap ver. Asla yıldız (*), kalın işaret (**), tire (-) gibi işaretler kullanma. Düz metin olarak yaz. Özel karakter kullanma. Maddeleri '•' ile ayırabilirsin."},
                    {"role": "user", "content": soru}
                ],
                "temperature": 0.3,
                "max_tokens": 300
            }
            
            response = requests.post(DEEPSEEK_API_URL, headers=headers, json=data)
            response_json = response.json()
            
            if "error" in response_json:
                bot.reply_to(message, f"😵 API Hatası")
                return
            
            cevap = response_json["choices"][0]["message"]["content"]
            
            cevap = cevap.replace('*', '')
            cevap = cevap.replace('_', '')
            cevap = cevap.replace('`', '')
            cevap = cevap.replace('#', '')
            cevap = cevap.replace('**', '')
            cevap = cevap.replace('__', '')
            
            cevap = re.sub(r'\n\s*\n', '\n\n', cevap)
            
            bot.reply_to(message.reply_to_message, cevap.strip())
            
        except Exception as e:
            bot.reply_to(message, f"😵 Hata")
    
    else:
        soru = message.text.replace('/ai', '', 1).strip()
        
        if not soru:
            bot.reply_to(message, "❌ Soru yaz veya bir mesajı yanıtla.")
            return

        bot.send_chat_action(message.chat.id, 'typing')
        
        try:
            headers = {
                "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
                "Content-Type": "application/json"
            }
            
            data = {
                "model": "deepseek-chat",
                "messages": [
                    {"role": "system", "content": "Sade ve anlaşılır cevap ver. Asla yıldız (*), kalın işaret (**), tire (-) gibi işaretler kullanma. Düz metin olarak yaz. Özel karakter kullanma. Maddeleri '•' ile ayırabilirsin."},
                    {"role": "user", "content": soru}
                ],
                "temperature": 0.3,
                "max_tokens": 300
            }
            
            response = requests.post(DEEPSEEK_API_URL, headers=headers, json=data)
            response_json = response.json()
            
            if "error" in response_json:
                bot.reply_to(message, f"😵 API Hatası")
                return
            
            cevap = response_json["choices"][0]["message"]["content"]
            
            cevap = cevap.replace('*', '')
            cevap = cevap.replace('_', '')
            cevap = cevap.replace('`', '')
            cevap = cevap.replace('#', '')
            cevap = cevap.replace('**', '')
            cevap = cevap.replace('__', '')
            
            cevap = re.sub(r'\n\s*\n', '\n\n', cevap)
            
            bot.reply_to(message, cevap.strip())
                
        except Exception as e:
            bot.reply_to(message, f"😵 Hata")

# ==================== QUIZ KOMUTLARI ====================
@bot.message_handler(commands=['newquiz'])
def newquiz(message):
    if message.chat.type != "private":
        bot.reply_to(message, "❌ Bu komut sadece özelde çalışır!")
        return
    
    user_id = message.from_user.id
    user_sessions[user_id] = {'state': 'waiting_name'}
    
    bot.reply_to(message, "📝 Test adı yaz (/atla geç):")

@bot.message_handler(func=lambda message: message.from_user.id in user_sessions and user_sessions[message.from_user.id].get('state') == 'waiting_name')
def process_test_name(message):
    user_id = message.from_user.id
    
    if message.text == '/atla':
        name = f"Test {len(get_tests(user_id)) + 1}"
    else:
        name = message.text
    
    user_sessions[user_id].update({
        'state': 'collecting_photos',
        'test_id': datetime.now().strftime("%y%m%d%H%M%S"),
        'test_name': name,
        'fotolar': []
    })
    
    bot.reply_to(message, f"✅ '{name}' oluşturuldu!\n\n📸 Fotoğrafları gönder. Bitince /cevaplar")

@bot.message_handler(content_types=['photo'], func=lambda message: message.from_user.id in user_sessions and user_sessions[message.from_user.id].get('state') == 'collecting_photos')
def handle_photo(message):
    user_id = message.from_user.id
    session = user_sessions[user_id]
    
    session['fotolar'].append(message.photo[-1].file_id)
    count = len(session['fotolar'])
    
    if count >= MAX_SORU:
        bot.reply_to(message, f"📸 Maksimum {MAX_SORU} soruya ulaşıldı. /cevaplar yaz.")
    else:
        bot.reply_to(message, f"📸 {count}. foto alındı. Devam et veya /cevaplar")

@bot.message_handler(commands=['cevaplar'], func=lambda message: message.from_user.id in user_sessions)
def cevaplar_command(message):
    user_id = message.from_user.id
    session = user_sessions[user_id]
    
    if not session.get('fotolar'):
        bot.reply_to(message, "❌ Önce fotoğraf gönder!")
        return
    
    session['state'] = 'waiting_answers'
    
    bot.reply_to(
        message,
        f"📝 {len(session['fotolar'])} soru için cevapları yaz:\n`1A 2B 3C 4D 5E`",
        parse_mode='Markdown'
    )

@bot.message_handler(func=lambda message: message.from_user.id in user_sessions and user_sessions[message.from_user.id].get('state') == 'waiting_answers')
def process_answers(message):
    user_id = message.from_user.id
    session = user_sessions[user_id]
    
    text = message.text.upper().strip()
    fotolar = session['fotolar']
    
    cevaplar = {}
    for part in text.split():
        if len(part) >= 2 and part[0].isdigit():
            no = int(''.join(filter(str.isdigit, part)))
            harf = ''.join(filter(str.isalpha, part))
            if harf in 'ABCDE':
                cevaplar[no] = harf
    
    if len(cevaplar) != len(fotolar):
        bot.reply_to(
            message,
            f"❌ {len(fotolar)} soru için {len(cevaplar)} cevap girdin! Tekrar dene:\n`1A 2B 3C 4D 5E`",
            parse_mode='Markdown'
        )
        return
    
    test_id = session['test_id']
    test_name = session['test_name']
    
    save_test(test_id, user_id, test_name, len(fotolar), 30)
    save_questions(test_id, fotolar, cevaplar)
    
    if user_id not in sessions:
        sessions[user_id] = {}
    
    sessions[user_id][test_id] = {
        'name': test_name,
        'count': len(fotolar),
        'time_limit': 30,
        'questions': {i: (fotolar[i-1], cevaplar[i]) for i in range(1, len(fotolar)+1)}
    }
    
    cevap_metni = ' '.join([f"{no}{harf}" for no, harf in sorted(cevaplar.items())])
    bot.reply_to(
        message,
        f"✅ *{test_name}* kaydedildi!\n\n"
        f"📝 {len(fotolar)} soru\n"
        f"🔑 {cevap_metni}\n"
        f"⏱ Varsayılan süre: 30 sn\n\n"
        f"/testlerim - Testlerini görüntüle ve düzenle\n"
        f"/startquiz - Grupta başlat",
        parse_mode='Markdown'
    )
    
    del user_sessions[user_id]

@bot.message_handler(commands=['testlerim'])
def testlerim(message):
    user_id = message.from_user.id
    tests = get_tests(user_id)
    
    if not tests:
        bot.reply_to(message, "📭 Testin yok. /newquiz ile oluştur.")
        return
    
    if user_id not in sessions:
        sessions[user_id] = {}
    
    markup = types.InlineKeyboardMarkup(row_width=1)
    for tid, name, count, tl in tests:
        if tid not in sessions[user_id]:
            sessions[user_id][tid] = {
                'name': name, 
                'count': count, 
                'time_limit': tl,
                'questions': get_questions(tid)
            }
        
        stats = get_test_stats(tid)
        button_text = f"{name} ({count} soru) - {stats['total']} çözüm"
        markup.add(types.InlineKeyboardButton(button_text, callback_data=f"test_{tid}"))
    
    bot.reply_to(message, "📚 *TESTLERİN*", reply_markup=markup, parse_mode='Markdown')

@bot.message_handler(commands=['gecmis'])
def gecmis(message):
    user_id = message.from_user.id
    rows = get_user_history(user_id)
    
    if not rows:
        try:
            bot.send_message(
                chat_id=user_id,
                text="📭 Henüz quiz çözmemişsin!"
            )
        except:
            bot.reply_to(message, "📭 Bana özelden mesaj atamıyorum. Önce özelden başlat")
        return
    
    text = "📊 *GEÇMİŞ SONUÇLAR*\n\n"
    for row in rows:
        text += format_history_line(
            row['date'], row['name'], 
            row['correct'], row['wrong'], row['empty'], row['net']
        ) + "\n\n"
    
    try:
        bot.send_message(
            chat_id=user_id,
            text=text,
            parse_mode='Markdown'
        )
        # Eğer komut grupta kullanıldıysa, bilgilendir
        if message.chat.type != "private":
            bot.reply_to(message, "📬 Geçmiş sonuçların özelden gönderildi!")
    except:
        bot.reply_to(message, "❌ Özelden mesaj gönderemiyorum. Botu özelde başlat")

@bot.message_handler(commands=['startquiz'])
def startquiz(message):
    user_id = message.from_user.id
    tests = get_tests(user_id)
    
    if not tests:
        bot.reply_to(message, "❌ Önce /newquiz ile test oluştur!")
        return
    
    # Aktif quiz kontrolü
    if message.chat.id in active_quizzes:
        bot.reply_to(message, "❌ Bu grupta zaten aktif bir quiz var! Önce bitir veya iptal et.")
        return
    
    markup = types.InlineKeyboardMarkup(row_width=1)
    for tid, name, count, tl in tests:
        markup.add(types.InlineKeyboardButton(name, callback_data=f"select_{tid}"))
    
    bot.reply_to(message, "📚 *BAŞLATILACAK TESTİ SEÇ*", reply_markup=markup, parse_mode='Markdown')

@bot.message_handler(commands=['dur', 'bitir'])
def dur(message):
    chat_id = message.chat.id
    user_id = message.from_user.id
    
    if chat_id in active_quizzes:
        if active_quizzes[chat_id]['owner_id'] == user_id:
            bot.reply_to(message, "⏹ Quiz bitiriliyor, sonuçlar hesaplanıyor...")
            show_final_results(chat_id, "⏹ *QUİZ ERKEN BİTTİ!*")
        else:
            bot.reply_to(message, "❌ Sadece quiz'i başlatan bitirebilir!")
    else:
        bot.reply_to(message, "❌ Aktif quiz yok!")

@bot.message_handler(commands=['sonuc'])
def sonuc(message):
    chat_id = message.chat.id
    
    if chat_id not in active_quizzes:
        bot.reply_to(message, "❌ Aktif quiz yok!")
        return
    
    quiz = active_quizzes[chat_id]
    
    if not quiz['participants']:
        bot.reply_to(message, "📭 Henüz katılımcı yok!")
        return
    
    results = []
    for p in quiz['participants'].values():
        net = p['correct'] - (p['wrong'] / 4)
        results.append((p['name'], p['correct'], p['wrong'], p['empty'], net))
    
    results.sort(key=lambda x: x[4], reverse=True)
    
    text = "📊 *ANLIK SONUÇLAR*\n\n"
    for name, correct, wrong, empty, net in results:
        text += format_result_line(name, correct, wrong, empty, net) + "\n"
    
    bot.reply_to(message, text, parse_mode='Markdown')

@bot.message_handler(commands=['iptal'])
def iptal(message):
    chat_id = message.chat.id
    user_id = message.from_user.id
    
    if user_id in user_sessions:
        del user_sessions[user_id]
        bot.reply_to(message, "❌ Test oluşturma iptal edildi!")
        return
    
    if chat_id in active_quizzes:
        del active_quizzes[chat_id]
        bot.reply_to(message, "❌ Quiz iptal edildi!")
    else:
        bot.reply_to(message, "❌ Aktif quiz yok!")

@bot.message_handler(commands=['atla'])
def atla(message):
    user_id = message.from_user.id
    if user_id in user_sessions and user_sessions[user_id].get('state') == 'waiting_name':
        process_test_name(message)

# ==================== QUIZ CALLBACK HANDLER ====================
@bot.callback_query_handler(func=lambda call: True)
def handle_callback(call):
    try:
        if call.data.startswith('select_'):
            select_test(call)
        elif call.data == 'start_quiz_now':
            start_quiz_now(call)
        elif call.data.startswith('ans_'):
            handle_answer(call)
        elif call.data.startswith(('test_', 'time_', 'set_', 'stats_', 'del_', 'confirm_', 'back_tests', 
                                   'edit_questions_', 'edit_question_', 'update_answer_', 'delete_question_')):
            test_menu(call)
    except Exception as e:
        bot.answer_callback_query(call.id, f"Hata: {str(e)}")

def select_test(call):
    bot.answer_callback_query(call.id)
    
    user_id = call.from_user.id
    tid = call.data[7:]
    chat_id = call.message.chat.id
    
    # Aktif quiz kontrolü
    if chat_id in active_quizzes:
        bot.edit_message_text(
            "❌ Bu grupta zaten aktif bir quiz var! Önce bitir veya iptal et.",
            chat_id,
            call.message.message_id
        )
        return
    
    if user_id not in sessions or tid not in sessions[user_id]:
        bot.edit_message_text("❌ Test bulunamadı!", chat_id, call.message.message_id)
        return
    
    t = sessions[user_id][tid]
    
    # Lobide katılımcı listesi yok - sadece başlat butonu
    bot.edit_message_text(
        f"🎯 *{t['name']}*\n"
        f"📝 {t['count']} soru\n"
        f"⏱ Her soru: {t['time_limit']} sn\n\n"
        f"Başlat'a tıkla, herkes çözebilsin!",
        chat_id,
        call.message.message_id,
        reply_markup=create_start_keyboard(),
        parse_mode='Markdown'
    )
    
    # Quiz'i hazırla ama başlatma
    active_quizzes[chat_id] = {
        'owner_id': user_id,
        'test_id': tid,
        'test': t,
        'q_no': 0,
        'participants': {},  # Katılımcı listesi boş, herkes katılabilir
        'waiting': False,
        'current_msg_id': None,
        'started': False,
        'question_start_time': None,
        'message_id': call.message.message_id
    }

def start_quiz_now(call):
    bot.answer_callback_query(call.id)
    
    user_id = call.from_user.id
    chat_id = call.message.chat.id
    
    if chat_id not in active_quizzes:
        bot.send_message(chat_id, "❌ Aktif quiz yok")
        return
    
    quiz = active_quizzes[chat_id]
    
    if quiz['owner_id'] != user_id:
        bot.send_message(chat_id, "❌ Sadece quiz'i oluşturan başlatabilir")
        return
    
    if quiz['started']:
        bot.send_message(chat_id, "❌ Quiz zaten başlamış")
        return
    
    quiz['started'] = True
    bot.edit_message_text("🚀 *QUİZ BAŞLIYOR*\n Herkes soruları çözebilir", chat_id, call.message.message_id, parse_mode='Markdown')
    
    threading.Timer(2, run_quiz_loop, args=[chat_id]).start()

def run_quiz_loop(chat_id):
    quiz = active_quizzes.get(chat_id)
    if not quiz or not quiz.get('started'):
        return
    
    t = quiz['test']
    
    for q_no in range(1, t['count'] + 1):
        if chat_id not in active_quizzes or not quiz.get('started'):
            break
        
        send_question(chat_id, q_no)
        time.sleep(t['time_limit'])
        
        if chat_id in active_quizzes and quiz.get('started'):
            process_question_results(chat_id, q_no)
    
    if chat_id in active_quizzes:
        show_final_results(chat_id, "🏁 *QUİZ TAMAMLANDI*")

def send_question(chat_id, q_no):
    quiz = active_quizzes[chat_id]
    t = quiz['test']
    
    quiz['q_no'] = q_no
    quiz['waiting'] = True
    quiz['question_start_time'] = datetime.now()
    
    photo, answer = t['questions'][q_no]
    
    msg = bot.send_photo(
        chat_id=chat_id,
        photo=photo,
        caption=f"📝 *Soru {q_no}/{t['count']}*\n⏱ {t['time_limit']} saniye",
        reply_markup=create_option_keyboard(quiz['owner_id'], q_no),
        parse_mode='Markdown'
    )
    
    quiz['current_msg_id'] = msg.message_id

def process_question_results(chat_id, q_no):
    quiz = active_quizzes.get(chat_id)
    if not quiz:
        return
    
    quiz['waiting'] = False
    t = quiz['test']
    dogru_cevap = t['questions'][q_no][1]
    
    try:
        bot.edit_message_reply_markup(
            chat_id=chat_id,
            message_id=quiz['current_msg_id'],
            reply_markup=None
        )
    except:
        pass
    
    # Yeni katılımcıları ekle (ilk defa cevap verenler)
    for p in quiz['participants'].values():
        if q_no not in p['answers']:
            p['empty'] += 1
        elif p['answers'][q_no] == dogru_cevap:
            p['correct'] += 1
        else:
            p['wrong'] += 1
    
    votes = {opt: [] for opt in 'ABCDE'}
    for p in quiz['participants'].values():
        ans = p['answers'].get(q_no)
        if ans in votes:
            votes[ans].append(p['name'])
    
    text = f"📝 *Soru {q_no}/{t['count']}*\n"
    text += f"✅ *Doğru Cevap: {dogru_cevap}*\n\n"
    text += "*Verilen Cevaplar:*\n"
    
    for opt in 'ABCDE':
        if votes[opt]:
            text += f"*{opt}* ({len(votes[opt])}): {', '.join(votes[opt])}\n"
        else:
            text += f"*{opt}*: -\n"
    
    boslar = [p['name'] for p in quiz['participants'].values() if q_no not in p['answers']]
    if boslar:
        text += f"\n*Boş:* {', '.join(boslar)}"
    
    bot.send_message(chat_id=chat_id, text=text, parse_mode='Markdown')
    time.sleep(2)

def show_final_results(chat_id, title):
    quiz = active_quizzes.pop(chat_id, None)
    if not quiz:
        return
    
    if not quiz['participants']:
        bot.send_message(chat_id=chat_id, text="📭 Kimse katılmadı!")
        return
    
    results = []
    for user_id, p in quiz['participants'].items():
        net = p['correct'] - (p['wrong'] / 4)
        
        save_result(
            quiz['test_id'], 
            user_id, 
            p['name'], 
            p['correct'], 
            p['wrong'], 
            p['empty']
        )
        
        results.append((p['name'], p['correct'], p['wrong'], p['empty'], net))
        
        try:
            bot.send_message(
                chat_id=user_id,
                text=format_detailed_result(p['name'], p['correct'], p['wrong'], p['empty'], net),
                parse_mode='Markdown'
            )
        except:
            pass
    
    results.sort(key=lambda x: x[4], reverse=True)
    
    text = f"{title}\n\n"
    for i, (name, correct, wrong, empty, net) in enumerate(results, 1):
        text += f"{i}. 👤 {name}: {correct} D  {wrong} Y  {empty} B  {net:.2f} NET\n"
    
    # SADECE BİR KERE GÖNDER
    bot.send_message(chat_id=chat_id, text=text, parse_mode='Markdown')

def handle_answer(call):
    user = call.from_user
    
    data = call.data.split('_')
    owner_id = int(data[1])
    q_no = int(data[2])
    choice = data[3]
    chat_id = call.message.chat.id
    
    if chat_id not in active_quizzes:
        bot.answer_callback_query(call.id, "⏳ Quiz bitti veya başlamadı!", show_alert=True)
        return
    
    quiz = active_quizzes[chat_id]
    
    if not quiz.get('started') or not quiz.get('waiting') or quiz['q_no'] != q_no:
        bot.answer_callback_query(call.id, "⏳ Bu soru için süre doldu!", show_alert=True)
        return
    
    # Kullanıcı daha önce katılmamışsa otomatik ekle
    if user.id not in quiz['participants']:
        quiz['participants'][user.id] = {
            'name': user.first_name,
            'answers': {},
            'correct': 0,
            'wrong': 0,
            'empty': 0
        }
    
    p = quiz['participants'][user.id]
    prev_answer = p['answers'].get(q_no)
    
    if prev_answer == choice:
        del p['answers'][q_no]
        bot.answer_callback_query(call.id, "Cevap iptal edildi!")
        bot.edit_message_reply_markup(
            chat_id,
            call.message.message_id,
            reply_markup=create_option_keyboard(owner_id, q_no)
        )
    else:
        p['answers'][q_no] = choice
        bot.answer_callback_query(call.id, f"{choice} seçildi!")
        bot.edit_message_reply_markup(
            chat_id,
            call.message.message_id,
            reply_markup=create_option_keyboard(owner_id, q_no, choice)
        )

def test_menu(call):
    bot.answer_callback_query(call.id)
    
    user_id = call.from_user.id
    chat_id = call.message.chat.id
    data = call.data
    
    if data.startswith('test_'):
        tid = data[5:]
        if user_id not in sessions or tid not in sessions[user_id]:
            bot.edit_message_text("❌ Test bulunamadı", chat_id, call.message.message_id)
            return
        
        t = sessions[user_id][tid]
        stats = get_test_stats(tid)
        
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(
            types.InlineKeyboardButton("🚀 TESTİ BAŞLAT", callback_data=f"select_{tid}"),
            types.InlineKeyboardButton("✏️ Soruları Düzenle", callback_data=f"edit_questions_{tid}"),
            types.InlineKeyboardButton("⏱ Süre Ayarla", callback_data=f"time_{tid}"),
            types.InlineKeyboardButton("📊 İstatistikler", callback_data=f"stats_{tid}"),
            types.InlineKeyboardButton("❌ Testi Sil", callback_data=f"del_{tid}"),
            types.InlineKeyboardButton("🔙 Geri Dön", callback_data="back_tests")
        )
        
        bot.edit_message_text(
            f"📚 *{t['name']}*\n\n"
            f"📝 Soru: {t['count']}\n"
            f"⏱ Süre: {t['time_limit']} sn\n"
            f"👥 Çözüm: {stats['total']}\n"
            f"📈 Ortalama Net: {stats['avg']}\n"
            f"🏆 En Yüksek Net: {stats['max']}",
            chat_id,
            call.message.message_id,
            reply_markup=markup,
            parse_mode='Markdown'
        )
    
    elif data.startswith('edit_questions_'):
        tid = data[15:]
        if user_id not in sessions or tid not in sessions[user_id]:
            bot.edit_message_text("❌ Test bulunamadı", chat_id, call.message.message_id)
            return
        
        t = sessions[user_id][tid]
        markup = types.InlineKeyboardMarkup(row_width=2)
        
        # Her soru için buton ekle
        for i in range(1, t['count'] + 1):
            cevap = t['questions'][i][1]
            markup.add(
                types.InlineKeyboardButton(f"Soru {i} (Cevap: {cevap})", callback_data=f"edit_question_{tid}_{i}")
            )
        
        markup.add(types.InlineKeyboardButton("🔙 Geri", callback_data=f"test_{tid}"))
        
        bot.edit_message_text(
            f"✏️ *{t['name']} - Sorular*\n\nDüzenlemek için soru seç:",
            chat_id,
            call.message.message_id,
            reply_markup=markup,
            parse_mode='Markdown'
        )
    
    elif data.startswith('edit_question_'):
        parts = data.split('_')
        tid = parts[2]
        q_no = int(parts[3])
        
        if user_id not in sessions or tid not in sessions[user_id]:
            bot.edit_message_text("❌ Test bulunamadı", chat_id, call.message.message_id)
            return
        
        t = sessions[user_id][tid]
        current_answer = t['questions'][q_no][1]
        
        markup = types.InlineKeyboardMarkup(row_width=2)
        # Cevap seçenekleri
        for opt in ['A', 'B', 'C', 'D', 'E']:
            if opt == current_answer:
                markup.add(types.InlineKeyboardButton(f"✅ {opt} (Mevcut)", callback_data=f"noop"))
            else:
                markup.add(types.InlineKeyboardButton(opt, callback_data=f"update_answer_{tid}_{q_no}_{opt}"))
        
        # Soruyu sil butonu
        markup.add(
            types.InlineKeyboardButton("🗑 Bu Soruyu Sil", callback_data=f"delete_question_{tid}_{q_no}"),
            types.InlineKeyboardButton("🔙 Geri", callback_data=f"edit_questions_{tid}")
        )
        
        bot.edit_message_text(
            f"✏️ *Soru {q_no} Düzenle*\n\nMevcut Cevap: {current_answer}\n\nYeni cevap seç veya soruyu sil:",
            chat_id,
            call.message.message_id,
            reply_markup=markup,
            parse_mode='Markdown'
        )
    
    elif data.startswith('update_answer_'):
        parts = data.split('_')
        tid = parts[2]
        q_no = int(parts[3])
        new_answer = parts[4]
        
        if user_id not in sessions or tid not in sessions[user_id]:
            bot.edit_message_text("❌ Test bulunamadı", chat_id, call.message.message_id)
            return
        
        # Veritabanında güncelle
        if update_question_answer(tid, q_no, new_answer):
            # Session'da güncelle
            sessions[user_id][tid]['questions'][q_no] = (sessions[user_id][tid]['questions'][q_no][0], new_answer)
            
            bot.edit_message_text(
                f"✅ Soru {q_no} cevabı {new_answer} olarak güncellendi!",
                chat_id,
                call.message.message_id
            )
            
            # Soru düzenleme ekranına dön
            time.sleep(1)
            call.data = f"edit_questions_{tid}"
            test_menu(call)
        else:
            bot.edit_message_text("❌ Güncelleme başarısız", chat_id, call.message.message_id)
    
    elif data.startswith('delete_question_'):
        parts = data.split('_')
        tid = parts[2]
        q_no = int(parts[3])
        
        if user_id not in sessions or tid not in sessions[user_id]:
            bot.edit_message_text("❌ Test bulunamadı", chat_id, call.message.message_id)
            return
        
        markup = types.InlineKeyboardMarkup(row_width=2)
        markup.add(
            types.InlineKeyboardButton("✅ EVET SİL", callback_data=f"confirm_delete_{tid}_{q_no}"),
            types.InlineKeyboardButton("❌ HAYIR", callback_data=f"edit_question_{tid}_{q_no}")
        )
        
        bot.edit_message_text(
            f"⚠️ *Soru {q_no} SİLİNSİN Mİ?*\n Bu işlem geri alınamaz!",
            chat_id,
            call.message.message_id,
            reply_markup=markup,
            parse_mode='Markdown'
        )
    
    elif data.startswith('confirm_delete_'):
        parts = data.split('_')
        tid = parts[2]
        q_no = int(parts[3])
        
        if user_id not in sessions or tid not in sessions[user_id]:
            bot.edit_message_text("❌ Test bulunamadı", chat_id, call.message.message_id)
            return
        
        # Soruyu sil ve numaraları güncelle
        if delete_question(tid, q_no):
            # Session'ı güncelle
            t = sessions[user_id][tid]
            new_questions = {}
            for i in range(1, t['count'] + 1):
                if i < q_no:
                    new_questions[i] = t['questions'][i]
                elif i > q_no:
                    new_questions[i-1] = t['questions'][i]
            
            sessions[user_id][tid]['questions'] = new_questions
            sessions[user_id][tid]['count'] = t['count'] - 1
            
            bot.edit_message_text(
                f"✅ Soru {q_no} silindi!",
                chat_id,
                call.message.message_id
            )
            
            # Soru listesine dön
            time.sleep(1)
            call.data = f"edit_questions_{tid}"
            test_menu(call)
        else:
            bot.edit_message_text("❌ Silme başarısız", chat_id, call.message.message_id)
    
    elif data.startswith('time_'):
        tid = data[5:]
        markup = types.InlineKeyboardMarkup(row_width=2)
        markup.add(
            types.InlineKeyboardButton("15 sn", callback_data=f"set_{tid}_15"),
            types.InlineKeyboardButton("30 sn", callback_data=f"set_{tid}_30"),
            types.InlineKeyboardButton("45 sn", callback_data=f"set_{tid}_45"),
            types.InlineKeyboardButton("60 sn", callback_data=f"set_{tid}_60"),
            types.InlineKeyboardButton("🔙 Geri", callback_data=f"test_{tid}")
        )
        bot.edit_message_text(
            "⏱ *SÜRE AYARLA*",
            chat_id,
            call.message.message_id,
            reply_markup=markup,
            parse_mode='Markdown'
        )
    
    elif data.startswith('set_'):
        parts = data.split('_')
        tid = parts[1]
        sec = int(parts[2])
        
        if user_id in sessions and tid in sessions[user_id]:
            # Veritabanında güncelle
            update_test_time_limit(tid, sec)
            # Session'da güncelle
            sessions[user_id][tid]['time_limit'] = sec
            
            bot.edit_message_text(
                f"✅ Süre {sec} saniye olarak ayarlandı!",
                chat_id,
                call.message.message_id
            )
            
            call.data = f"test_{tid}"
            test_menu(call)
    
    elif data.startswith('stats_'):
        tid = data[6:]
        stats = get_test_stats(tid)
        t = sessions[user_id][tid]
        
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton("🔙 Geri", callback_data=f"test_{tid}"))
        
        bot.edit_message_text(
            f"📊 *{t['name']} İstatistikleri*\n\n"
            f"👥 Toplam Katılımcı: {stats['total']}\n"
            f"📈 Ortalama Net: {stats['avg']}\n"
            f"🏆 En Yüksek Net: {stats['max']}\n"
            f"📝 Toplam Soru: {t['count']}",
            chat_id,
            call.message.message_id,
            reply_markup=markup,
            parse_mode='Markdown'
        )
    
    elif data.startswith('del_'):
        tid = data[4:]
        markup = types.InlineKeyboardMarkup(row_width=2)
        markup.add(
            types.InlineKeyboardButton("✅ EVET SİL", callback_data=f"confirm_{tid}"),
            types.InlineKeyboardButton("❌ HAYIR", callback_data=f"test_{tid}")
        )
        bot.edit_message_text(
            "⚠️ *TEST SİLİNSİN Mİ?*\n Bu işlem geri alınamaz!",
            chat_id,
            call.message.message_id,
            reply_markup=markup,
            parse_mode='Markdown'
        )
    
    elif data.startswith('confirm_'):
        tid = data[8:]
        if user_id in sessions and tid in sessions[user_id]:
            delete_test(tid)
            del sessions[user_id][tid]
        
        bot.edit_message_text(
            "✅ Test silindi!",
            chat_id,
            call.message.message_id
        )
        
        testlerim(call.message)
    
    elif data == 'back_tests':
        testlerim(call.message)
    
    elif data == 'noop':
        bot.answer_callback_query(call.id, "Bu zaten mevcut cevap!")

# ==================== LINGO TAHMİN İŞLEYİCİ ====================
@bot.message_handler(func=lambda m: True, content_types=['text'])
def handle_guess(message):
    chat_id = message.chat.id
    uid = message.from_user.id
    game = game_sessions.get(chat_id)

    if game and game.active and uid in game.players:
        if game.round_ended:
            return
        
        if game.answering:
            return

        text = tr_upper(message.text.strip())

        if len(text) != len(game.word) or text.startswith('/'): 
            return

        game.missed_rounds = 0
        feedback = get_feedback(text, game.word)
        game.guesses.append((game.player_names[uid], text, feedback))

        status = "playing"
        if text == game.word:
            game.answering = True
            game.round_ended = True
            status = "won"
            game.scores[uid] += (len(game.word) * 2)
        elif len(game.guesses) >= 5:
            game.round_ended = True
            status = "lost"

        try:
            bot.edit_message_text(
                chat_id=chat_id,
                message_id=game.last_msg_id,
                text=game.build_text(status),
                parse_mode="Markdown"
            )
        except:
            pass

        if status != "playing":
            game.stop_timer = True
            time.sleep(3)
            next_round(chat_id)

# ==================== ANA BAŞLANGIÇ ====================
if __name__ == '__main__':
    print("   /baslastabil - StabilBey komutları")
    print("   /baslaquiz - Quiz komutları")
    
    try:
        bot.infinity_polling(timeout=20, long_polling_timeout=10)
    except KeyboardInterrupt:
        print("\n👋 Bot durduruldu!")
    except Exception as e:
        print(f"❌ Hata: {e}")
        
