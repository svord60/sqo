import asyncio
import logging
import sqlite3
import random
import json
import time
import aiohttp
import hashlib
import os
from datetime import datetime, timedelta
from typing import Dict, List, Optional
from dotenv import load_dotenv

from telegram import (
    Update, 
    ReplyKeyboardMarkup, 
    InlineKeyboardMarkup, 
    InlineKeyboardButton
)
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    CallbackContext,
    filters
)

# ==================== ЗАГРУЗКА ПЕРЕМЕННЫХ ОКРУЖЕНИЯ ====================
load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
CRYPTO_BOT_TOKEN = os.getenv("CRYPTO_BOT_TOKEN")
ADMINS = [int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",")]

# ==================== КОНФИГУРАЦИЯ (ВСЁ ОСТАЛЬНОЕ ЗДЕСЬ) ====================
CHECK_SUBSCRIPTION = True
CHAT_INVITE_LINK = "https://t.me/+dKtzXfBCep5hZTAy"
AUCTION_CHANNEL = "@AuctionSFO"
GAME_CHAT_LINK = "https://t.me/+dKtzXfBCep5hZTAy"

MAX_DEPOSIT_PER_DAY = 5000.0
MAX_WITHDRAW_PER_DAY = 2000.0
ANTI_SPAM_DELAY = 0.5

MIN_BET = 0.1
MAX_BET = 1000.0
MIN_DEPOSIT = 0.1
MIN_WITHDRAW = 5.0
COMMISSION_GAME = 0.15
COMMISSION_AUCTION = 0.10
REFERRAL_BONUS = 1.0
REFERRAL_PERCENT = 0.03
CURRENCY = "$"

MIN_AUCTION_STEP = 10.0
AUCTION_DURATION_HOURS = 24
AUCTION_EXTENSION_MINUTES = 10

PHOTO_IDS = {
    "games": "AgACAgIAAxkDAAMGaUNA-5NmZZ9mUYIi_UWRXsOL-XEAApYOaxvSkRhKZjv8DWHmGEYBAAMCAAN5AAM2BA",
    "profile": "AgACAgIAAxkDAAMHaUNA-9uGd612JZCeX8JR_qHryFUAApcOaxvSkRhKXS-GoEIzrkABAAMCAAN5AAM2BA", 
    "bot": "AgACAgIAAxkDAAMIaUNA-66i0FHcBmDjtDzo49QcaU0AApgOaxvSkRhKNxRcTxCapTUBAAMCAAN5AAM2BA",
    "auction": "AgACAgIAAxkDAAMJaUNA_Hwbxeq9dKhciC6ZsEmoqKAAApkOaxvSkRhKOTWr9eqdqQkBAAMCAAN5AAM2BA"
}

AVAILABLE_GAMES = {
    "кости": {"emoji": "🎲", "min_players": 2, "max_players": 5},
    "дартс": {"emoji": "🎯", "min_players": 2, "max_players": 5},
    "футбол": {"emoji": "⚽", "min_players": 2, "max_players": 5},
    "боулинг": {"emoji": "🎳", "min_players": 2, "max_players": 5},
    "слоты": {"emoji": "🎰", "min_players": 2, "max_players": 5},
    "баскетбол": {"emoji": "🏀", "min_players": 2, "max_players": 5}
}

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('shteckbet.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


# ==================== БАЗА ДАННЫХ ====================
class Database:
    def __init__(self):
        self.conn = sqlite3.connect('shteckbet.db', check_same_thread=False)
        self.init_db()
        self.active_games = {}
        self.active_auctions = {}
        self.user_last_activity = {}
        self.cache = {}
        self.cache_timeout = 300
    
    def init_db(self):
        cursor = self.conn.cursor()
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                balance REAL DEFAULT 0.0,
                reserved_balance REAL DEFAULT 0.0,
                total_wins INTEGER DEFAULT 0,
                total_games INTEGER DEFAULT 0,
                total_deposits REAL DEFAULT 0.0,
                total_withdrawals REAL DEFAULT 0.0,
                reg_date TEXT,
                last_active TEXT,
                ref_by INTEGER,
                ref_count INTEGER DEFAULT 0,
                ref_earned REAL DEFAULT 0.0,
                is_subscribed BOOLEAN DEFAULT 0,
                is_banned BOOLEAN DEFAULT 0,
                daily_deposit REAL DEFAULT 0.0,
                daily_withdraw REAL DEFAULT 0.0,
                last_deposit_date TEXT
            )
        ''')
        
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_users_last_active ON users(last_active)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_users_balance ON users(balance)')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS games (
                game_id TEXT PRIMARY KEY,
                game_type TEXT,
                bet REAL,
                players_count INTEGER,
                players TEXT,
                dice_values TEXT,
                status TEXT DEFAULT 'waiting',
                winner_id INTEGER,
                prize REAL DEFAULT 0.0,
                created_at TEXT,
                started_at TEXT,
                finished_at TEXT,
                commission REAL DEFAULT 0.0,
                chat_message_id TEXT,
                chat_id INTEGER
            )
        ''')
        
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_games_status ON games(status)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_games_chat_id ON games(chat_id)')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                type TEXT,
                amount REAL,
                status TEXT DEFAULT 'completed',
                details TEXT,
                created_at TEXT,
                hash TEXT UNIQUE
            )
        ''')
        
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_transactions_user_id ON transactions(user_id)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_transactions_created_at ON transactions(created_at)')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS auctions (
                auction_id TEXT PRIMARY KEY,
                item_name TEXT,
                start_price REAL,
                current_price REAL,
                current_bidder_id INTEGER,
                current_bidder_name TEXT,
                current_bidder_username TEXT,
                bid_count INTEGER DEFAULT 0,
                end_time TEXT,
                status TEXT DEFAULT 'active',
                created_by INTEGER,
                created_at TEXT,
                last_bid_at TEXT,
                channel_message_id TEXT,
                winner_id INTEGER,
                winner_prize REAL DEFAULT 0.0,
                commission REAL DEFAULT 0.0
            )
        ''')
        
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_auctions_status ON auctions(status)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_auctions_end_time ON auctions(end_time)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_auctions_current_bidder ON auctions(current_bidder_id)')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS auction_bids (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                auction_id TEXT,
                user_id INTEGER,
                amount REAL,
                bid_time TEXT
            )
        ''')
        
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_auction_bids_auction ON auction_bids(auction_id)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_auction_bids_user ON auction_bids(user_id)')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS promocodes (
                code TEXT PRIMARY KEY,
                amount REAL,
                activations_total INTEGER,
                activations_left INTEGER,
                created_by INTEGER,
                created_at TEXT,
                expires_at TEXT,
                is_active BOOLEAN DEFAULT 1
            )
        ''')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS promocode_activations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                code TEXT,
                activated_at TEXT
            )
        ''')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS withdrawals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                amount REAL,
                usdt_amount REAL,
                status TEXT DEFAULT 'pending',
                admin_id INTEGER,
                admin_comment TEXT,
                created_at TEXT,
                updated_at TEXT,
                tx_hash TEXT
            )
        ''')
        
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_withdrawals_status ON withdrawals(status)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_withdrawals_user ON withdrawals(user_id)')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS deposits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                amount REAL,
                usdt_amount REAL,
                invoice_id TEXT UNIQUE,
                status TEXT DEFAULT 'pending',
                created_at TEXT,
                paid_at TEXT,
                tx_hash TEXT
            )
        ''')
        
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_deposits_invoice ON deposits(invoice_id)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_deposits_status ON deposits(status)')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS support_tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                user_message TEXT,
                status TEXT DEFAULT 'open',
                admin_id INTEGER,
                admin_reply TEXT,
                created_at TEXT,
                replied_at TEXT
            )
        ''')
        
        # anti-fraud таблицы
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS user_ips (
                user_id INTEGER PRIMARY KEY,
                ip_address TEXT,
                first_seen TEXT,
                last_seen TEXT
            )
        ''')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS fraud_alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                alert_type TEXT,
                details TEXT,
                created_at TEXT
            )
        ''')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS ip_referral_limits (
                ip_address TEXT PRIMARY KEY,
                ref_count INTEGER DEFAULT 0,
                first_ref_at TEXT,
                last_ref_at TEXT
            )
        ''')
        
        self.conn.commit()
    
    def execute(self, query: str, params: tuple = ()):
        cursor = self.conn.cursor()
        cursor.execute(query, params)
        if query.strip().upper().startswith('SELECT'):
            return cursor.fetchall()
        else:
            self.conn.commit()
            return cursor.rowcount
    
    def get_user(self, user_id: int) -> Optional[Dict]:
        cache_key = f"user_{user_id}"
        if cache_key in self.cache:
            cached_data, timestamp = self.cache[cache_key]
            if time.time() - timestamp < self.cache_timeout:
                return cached_data
        
        result = self.execute('SELECT * FROM users WHERE user_id = ?', (user_id,))
        if result:
            columns = ['user_id', 'username', 'first_name', 'balance', 'reserved_balance',
                      'total_wins', 'total_games', 'total_deposits', 'total_withdrawals',
                      'reg_date', 'last_active', 'ref_by', 'ref_count', 'ref_earned',
                      'is_subscribed', 'is_banned', 'daily_deposit', 'daily_withdraw',
                      'last_deposit_date']
            user_data = dict(zip(columns, result[0]))
            self.cache[cache_key] = (user_data, time.time())
            return user_data
        return None
    
    def create_user(self, user_id: int, username: str, first_name: str, ref_by: int = None):
        now = datetime.now().isoformat()
        self.execute(
            '''INSERT OR IGNORE INTO users 
               (user_id, username, first_name, reg_date, last_active, ref_by) 
               VALUES (?, ?, ?, ?, ?, ?)''',
            (user_id, username, first_name, now, now, ref_by)
        )
        self.cache.pop(f"user_{user_id}", None)
        
        if ref_by and ref_by != user_id:
            db.update_balance(ref_by, REFERRAL_BONUS)
            self.execute(
                'UPDATE users SET ref_count = ref_count + 1, ref_earned = ref_earned + ? WHERE user_id = ?',
                (REFERRAL_BONUS, ref_by)
            )
            self.add_transaction(ref_by, "ref_bonus", REFERRAL_BONUS, details=f"За приглашение {user_id}")
            self.cache.pop(f"user_{ref_by}", None)
    
    def update_balance(self, user_id: int, amount: float, reserved: bool = False):
        if reserved:
            query = 'UPDATE users SET reserved_balance = reserved_balance + ? WHERE user_id = ?'
        else:
            query = 'UPDATE users SET balance = balance + ? WHERE user_id = ?'
        
        self.execute(query, (amount, user_id))
        self.execute(
            'UPDATE users SET last_active = ? WHERE user_id = ?',
            (datetime.now().isoformat(), user_id)
        )
        self.cache.pop(f"user_{user_id}", None)
    
    def add_transaction(self, user_id: int, trans_type: str, amount: float, 
                       status: str = 'completed', details: str = ''):
        now = datetime.now().isoformat()
        tx_hash = hashlib.sha256(f"{user_id}{trans_type}{amount}{now}{details}".encode()).hexdigest()
        try:
            self.execute(
                '''INSERT INTO transactions (user_id, type, amount, status, details, created_at, hash) 
                   VALUES (?, ?, ?, ?, ?, ?, ?)''',
                (user_id, trans_type, amount, status, details, now, tx_hash)
            )
            if trans_type == 'deposit' and amount > 0:
                self.execute(
                    'UPDATE users SET total_deposits = total_deposits + ? WHERE user_id = ?',
                    (amount, user_id)
                )
                today = datetime.now().strftime('%Y-%m-%d')
                user = self.get_user(user_id)
                if user['last_deposit_date'] == today:
                    new_daily = user['daily_deposit'] + amount
                else:
                    new_daily = amount
                self.execute(
                    'UPDATE users SET daily_deposit = ?, last_deposit_date = ? WHERE user_id = ?',
                    (new_daily, today, user_id)
                )
            elif trans_type == 'withdraw' and amount < 0:
                self.execute(
                    'UPDATE users SET total_withdrawals = total_withdrawals + ? WHERE user_id = ?',
                    (-amount, user_id)
                )
            return True
        except Exception as e:
            logger.error(f"Ошибка добавления транзакции: {e}")
            return False
    
    def create_game(self, game_id: str, game_type: str, bet: float, 
                   creator_id: int, players_count: int = 2, chat_id: int = None):
        now = datetime.now().isoformat()
        players = [creator_id] + [0] * (players_count - 1)
        self.execute(
            '''INSERT INTO games (game_id, game_type, bet, players_count, players, created_at, chat_id) 
               VALUES (?, ?, ?, ?, ?, ?, ?)''',
            (game_id, game_type, bet, players_count, json.dumps(players), now, chat_id)
        )
        self.active_games[game_id] = {
            'game_id': game_id,
            'game_type': game_type,
            'bet': bet,
            'creator_id': creator_id,
            'players_count': players_count,
            'players': players,
            'status': 'waiting',
            'created_at': now,
            'dice_values': {},
            'chat_id': chat_id,
            'answers': {},
            'waiting_answers': False
        }
    
    def get_game(self, game_id: str) -> Optional[Dict]:
        if game_id in self.active_games:
            return self.active_games[game_id]
        result = self.execute('SELECT * FROM games WHERE game_id = ?', (game_id,))
        if result:
            columns = ['game_id', 'game_type', 'bet', 'players_count', 'players',
                      'dice_values', 'status', 'winner_id', 'prize', 'created_at',
                      'started_at', 'finished_at', 'commission', 'chat_message_id', 'chat_id']
            game = dict(zip(columns, result[0]))
            game['players'] = json.loads(game['players'])
            game['dice_values'] = json.loads(game['dice_values']) if game['dice_values'] else {}
            return game
        return None
    
    def join_game(self, game_id: str, user_id: int) -> bool:
        game = self.get_game(game_id)
        if not game or user_id in game['players']:
            return False
        for i in range(len(game['players'])):
            if game['players'][i] == 0:
                game['players'][i] = user_id
                break
        self.execute(
            'UPDATE games SET players = ? WHERE game_id = ?',
            (json.dumps(game['players']), game_id)
        )
        if game_id in self.active_games:
            self.active_games[game_id]['players'] = game['players']
        return True
    
    def start_game(self, game_id: str):
        now = datetime.now().isoformat()
        self.execute(
            'UPDATE games SET status = "active", started_at = ? WHERE game_id = ?',
            (now, game_id)
        )
        if game_id in self.active_games:
            self.active_games[game_id]['status'] = 'active'
    
    def finish_game(self, game_id: str, winner_id: int, prize: float, commission: float):
        now = datetime.now().isoformat()
        self.execute(
            '''UPDATE games SET status = "finished", winner_id = ?, prize = ?, 
               commission = ?, finished_at = ? WHERE game_id = ?''',
            (winner_id, prize, commission, now, game_id)
        )
        if game_id in self.active_games:
            del self.active_games[game_id]
        game = self.get_game(game_id)
        self.execute(
            'UPDATE users SET total_wins = total_wins + 1, total_games = total_games + 1 WHERE user_id = ?',
            (winner_id,)
        )
        for player_id in game['players']:
            if player_id != 0 and player_id != winner_id:
                self.execute(
                    'UPDATE users SET total_games = total_games + 1 WHERE user_id = ?',
                    (player_id,)
                )
    
    def get_auction(self, auction_id: str):
        cache_key = f"auction_{auction_id}"
        if cache_key in self.cache:
            cached_data, timestamp = self.cache[cache_key]
            if time.time() - timestamp < 60:
                return cached_data
        result = self.execute('SELECT * FROM auctions WHERE auction_id = ?', (auction_id,))
        if result:
            columns = ['auction_id', 'item_name', 'start_price', 'current_price',
                      'current_bidder_id', 'current_bidder_name', 'current_bidder_username',
                      'bid_count', 'end_time', 'status', 'created_by', 'created_at',
                      'last_bid_at', 'channel_message_id', 'winner_id', 'winner_prize', 'commission']
            auction_data = dict(zip(columns, result[0]))
            self.cache[cache_key] = (auction_data, time.time())
            return auction_data
        return None
    
    def get_active_auctions(self):
        result = self.execute("SELECT * FROM auctions WHERE status = 'active'")
        auctions = []
        if result:
            columns = ['auction_id', 'item_name', 'start_price', 'current_price',
                      'current_bidder_id', 'current_bidder_name', 'current_bidder_username',
                      'bid_count', 'end_time', 'status', 'created_by', 'created_at',
                      'last_bid_at', 'channel_message_id', 'winner_id', 'winner_prize', 'commission']
            for row in result:
                auctions.append(dict(zip(columns, row)))
        return auctions
    
    def add_auction_bid(self, auction_id: str, user_id: int, amount: float):
        now = datetime.now().isoformat()
        self.execute(
            '''INSERT INTO auction_bids (auction_id, user_id, amount, bid_time) 
               VALUES (?, ?, ?, ?)''',
            (auction_id, user_id, amount, now)
        )
        self.cache.pop(f"auction_{auction_id}", None)
    
    # anti-fraud методы
    def save_user_ip(self, user_id: int, ip: str):
        now = datetime.now().isoformat()
        self.execute('''
            INSERT OR REPLACE INTO user_ips (user_id, ip_address, first_seen, last_seen)
            VALUES (?, ?, COALESCE((SELECT first_seen FROM user_ips WHERE user_id = ?), ?), ?)
        ''', (user_id, ip, user_id, now, now))
    
    def check_ip_referral_limit(self, ip: str) -> bool:
        result = self.execute('SELECT ref_count FROM ip_referral_limits WHERE ip_address = ?', (ip,))
        if result:
            return result[0][0] >= 10
        return False
    
    def add_ip_referral(self, ip: str):
        now = datetime.now().isoformat()
        self.execute('''
            INSERT INTO ip_referral_limits (ip_address, ref_count, first_ref_at, last_ref_at)
            VALUES (?, 1, ?, ?)
            ON CONFLICT(ip_address) DO UPDATE SET
                ref_count = ref_count + 1,
                last_ref_at = ?
        ''', (ip, now, now, now))
    
    def add_fraud_alert(self, user_id: int, alert_type: str, details: str):
        self.execute('''
            INSERT INTO fraud_alerts (user_id, alert_type, details, created_at)
            VALUES (?, ?, ?, ?)
        ''', (user_id, alert_type, details, datetime.now().isoformat()))
        logger.warning(f"fraud alert: user {user_id} - {alert_type} - {details}")
    
    def is_suspicious_activity(self, user_id: int, ip: str) -> bool:
        accounts_from_ip = self.execute('SELECT COUNT(*) FROM user_ips WHERE ip_address = ?', (ip,))
        if accounts_from_ip and accounts_from_ip[0][0] > 5:
            self.add_fraud_alert(user_id, "multiple_accounts", f"ip {ip} has {accounts_from_ip[0][0]} accounts")
            return True
        recent_regs = self.execute('''
            SELECT COUNT(*) FROM users 
            WHERE user_id IN (SELECT user_id FROM user_ips WHERE ip_address = ?)
            AND reg_date > datetime('now', '-1 hour')
        ''', (ip,))
        if recent_regs and recent_regs[0][0] > 3:
            self.add_fraud_alert(user_id, "rapid_registration", f"ip {ip} registered {recent_regs[0][0]} accounts in 1 hour")
            return True
        if self.check_ip_referral_limit(ip):
            self.add_fraud_alert(user_id, "referral_limit_exceeded", f"ip {ip} exceeded referral limit")
            return True
        return False


db = Database()


# ==================== CRYPTO BOT API ====================
class CryptoPay:
    def __init__(self, token: str):
        self.token = token
        self.base_url = "https://pay.crypt.bot/api"
        self.session = None
    
    async def ensure_session(self):
        if not self.session or self.session.closed:
            self.session = aiohttp.ClientSession()
    
    async def create_invoice(self, amount: float, user_id: int, currency: str = 'USDT'):
        try:
            await self.ensure_session()
            url = f"{self.base_url}/createInvoice"
            headers = {'Crypto-Pay-API-Token': self.token}
            payload_data = f"deposit_{user_id}_{int(time.time())}_{random.randint(1000, 9999)}"
            data = {
                'asset': currency,
                'amount': str(amount),
                'description': f'пополнение баланса shteckbet id:{user_id}',
                'hidden_message': '✅ оплата прошла успешно! баланс будет зачислен автоматически.',
                'paid_btn_name': 'openBot',
                'paid_btn_url': 'https://t.me/ShteckBetBot',
                'payload': payload_data,
                'allow_comments': False,
                'allow_anonymous': False,
                'expires_in': 3600
            }
            async with self.session.post(url, headers=headers, json=data) as response:
                result = await response.json()
                if result.get('ok'):
                    invoice = result['result']
                    return {
                        'invoice_id': invoice['invoice_id'],
                        'pay_url': invoice['bot_invoice_url'],
                        'amount': float(invoice['amount']),
                        'currency': invoice['asset'],
                        'status': invoice['status'],
                        'payload': payload_data
                    }
                else:
                    logger.error(f"cryptopay api error: {result}")
                    return None
        except Exception as e:
            logger.error(f"cryptopay create_invoice error: {e}")
            return None
    
    async def check_invoice(self, invoice_id: str):
        try:
            await self.ensure_session()
            url = f"{self.base_url}/getInvoices"
            headers = {'Crypto-Pay-API-Token': self.token}
            params = {'invoice_ids': invoice_id}
            async with self.session.get(url, headers=headers, params=params) as response:
                result = await response.json()
                if result.get('ok') and result['result']['items']:
                    invoice = result['result']['items'][0]
                    return {
                        'invoice_id': invoice['invoice_id'],
                        'status': invoice['status'],
                        'paid_at': invoice.get('paid_at'),
                        'amount': float(invoice['amount']),
                        'currency': invoice['asset'],
                        'payload': invoice.get('payload', ''),
                        'hash': invoice.get('hash', '')
                    }
                return None
        except Exception as e:
            logger.error(f"cryptopay check_invoice error: {e}")
            return None
    
    async def create_withdrawal(self, amount: float, user_id: int, address: str = None):
        try:
            logger.info(f"withdrawal request: user {user_id}, amount {amount}")
            return {
                'withdrawal_id': f"wd_{user_id}_{int(time.time())}",
                'amount': amount,
                'status': 'pending',
                'note': 'вывод будет обработан администратором вручную'
            }
        except Exception as e:
            logger.error(f"cryptopay create_withdrawal error: {e}")
            return None
    
    async def close(self):
        if self.session:
            await self.session.close()


crypto_pay = CryptoPay(CRYPTO_BOT_TOKEN)


# ==================== ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ====================
def clear_all_states(context: CallbackContext):
    states_to_clear = [
        'awaiting_deposit',
        'awaiting_withdraw', 
        'awaiting_transfer',
        'awaiting_promocode',
        'awaiting_auction_bid',
        'waiting_for_support',
        'admin_creating_promo',
        'admin_creating_auction',
        'admin_broadcasting'
    ]
    for state in states_to_clear:
        context.user_data.pop(state, None)


# ==================== ИНЛАЙН КЛАВИАТУРЫ ====================
def get_main_menu():
    keyboard = [
        [InlineKeyboardButton("📰 игры", callback_data="main_games"),
         InlineKeyboardButton("🎩 профиль", callback_data="main_profile")],
        [InlineKeyboardButton("🤖 о боте", callback_data="main_about"),
         InlineKeyboardButton("✍ поддержка", callback_data="main_support")]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_games_menu():
    keyboard = [
        [InlineKeyboardButton("🏆 аукцион", callback_data="games_auction")],
        [InlineKeyboardButton("🎮 игры в чате", url=GAME_CHAT_LINK)],
        [InlineKeyboardButton("◀️ назад", callback_data="back_main")]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_profile_menu():
    keyboard = [
        [InlineKeyboardButton("партнёрка", callback_data="profile_referral")],
        [InlineKeyboardButton("передать", callback_data="profile_transfer")],
        [InlineKeyboardButton("пополнить", callback_data="profile_deposit")],
        [InlineKeyboardButton("вывести", callback_data="profile_withdraw")],
        [InlineKeyboardButton("промокоды", callback_data="profile_promocodes")],
        [InlineKeyboardButton("назад", callback_data="back_main")]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_about_menu():
    keyboard = [
        [InlineKeyboardButton("админ 1", url="https://t.me/shtecks")],
        [InlineKeyboardButton("админ 2", url="https://t.me/swordSar")],
        [InlineKeyboardButton("чат проекта", url=CHAT_INVITE_LINK)],
        [InlineKeyboardButton("назад", callback_data="back_main")]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_support_menu():
    keyboard = [
        [InlineKeyboardButton("написать в поддержку", callback_data="support_write")],
        [InlineKeyboardButton("назад", callback_data="back_main")]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_back_button(target: str = "back_main"):
    keyboard = [[InlineKeyboardButton("назад", callback_data=target)]]
    return InlineKeyboardMarkup(keyboard)

def get_auction_menu():
    keyboard = [
        [InlineKeyboardButton("перейти в аукцион", url=f"https://t.me/{AUCTION_CHANNEL[1:]}")],
        [InlineKeyboardButton("назад", callback_data="back_games")]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_auction_bid_keyboard(auction_id: str):
    keyboard = [
        [InlineKeyboardButton("сделать ставку", callback_data=f"auction_bid_{auction_id}")],
        [InlineKeyboardButton("назад", callback_data="back_main")]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_auction_message_keyboard(auction_id: str):
    keyboard = [
        [InlineKeyboardButton("сделать ставку", url=f"https://t.me/ShteckBetBot?start=auction_{auction_id}")]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_verification_keyboard():
    keyboard = [
        [InlineKeyboardButton("вступить в чат", url=CHAT_INVITE_LINK)],
        [InlineKeyboardButton("я вступил", callback_data="check_subscription")]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_payment_keyboard(pay_url: str):
    keyboard = [
        [InlineKeyboardButton("оплатить в cryptobot", url=pay_url)],
        [InlineKeyboardButton("проверить оплату", callback_data="check_payment")]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_withdrawal_keyboard(withdrawal_id: str):
    keyboard = [
        [InlineKeyboardButton("подтвердить вывод", callback_data=f"approve_wd_{withdrawal_id}")],
        [InlineKeyboardButton("отклонить вывод", callback_data=f"reject_wd_{withdrawal_id}")]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_admin_menu():
    keyboard = [
        [InlineKeyboardButton("статистика", callback_data="admin_stats")],
        [InlineKeyboardButton("создать промокод", callback_data="admin_create_promo")],
        [InlineKeyboardButton("заявки на вывод", callback_data="admin_withdrawals")],
        [InlineKeyboardButton("запустить аукцион", callback_data="admin_start_auction")],
        [InlineKeyboardButton("техподдержка", callback_data="admin_support")],
        [InlineKeyboardButton("рассылка", callback_data="admin_broadcast")],
        [InlineKeyboardButton("проверить платежи", callback_data="admin_check_payments")],
        [InlineKeyboardButton("назад", callback_data="back_main")]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_transfer_confirm_keyboard(target_id: int, amount: float):
    keyboard = [
        [InlineKeyboardButton("подтвердить", callback_data=f"transfer_confirm_{target_id}_{amount}")],
        [InlineKeyboardButton("отмена", callback_data="cancel_transfer")]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_support_cancel_keyboard():
    keyboard = [[InlineKeyboardButton("отменить", callback_data="cancel_support")]]
    return InlineKeyboardMarkup(keyboard)

def get_withdraw_confirm_keyboard(amount: float):
    keyboard = [
        [InlineKeyboardButton("подтвердить", callback_data=f"withdraw_confirm_{amount}")],
        [InlineKeyboardButton("отмена", callback_data="cancel_withdraw")]
    ]
    return InlineKeyboardMarkup(keyboard)


async def safe_edit_message(query, text: str, reply_markup=None, parse_mode='HTML'):
    try:
        await query.edit_message_text(
            text=text,
            reply_markup=reply_markup,
            parse_mode=parse_mode
        )
    except Exception as e1:
        try:
            await query.edit_message_caption(
                caption=text,
                reply_markup=reply_markup,
                parse_mode=parse_mode
            )
        except Exception as e2:
            logger.error(f"ошибка редактирования сообщения: {e2}")
            try:
                await query.message.reply_text(
                    text=text,
                    reply_markup=reply_markup,
                    parse_mode=parse_mode
                )
                try:
                    await query.delete_message()
                except:
                    pass
            except Exception as e3:
                logger.error(f"ошибка отправки сообщения: {e3}")


async def quick_balance_check(update: Update, context: CallbackContext):
    user = update.effective_user
    text = update.message.text.strip().lower()
    if text in ['б', 'баланс', 'balance', 'b']:
        user_data = db.get_user(user.id)
        if user_data and not user_data['is_banned']:
            now = time.time()
            last_activity = db.user_last_activity.get(user.id, 0)
            if now - last_activity < ANTI_SPAM_DELAY:
                return
            db.user_last_activity[user.id] = now
            total_balance = user_data['balance'] + user_data['reserved_balance']
            response = f"💰 <b>ваш баланс:</b> <i>({total_balance:.2f}{CURRENCY})</i>"
            await update.message.reply_text(
                response,
                reply_to_message_id=update.message.message_id,
                parse_mode='HTML'
            )
            return True
    return False


# ==================== ОСНОВНЫЕ ОБРАБОТЧИКИ ====================
async def start_handler(update: Update, context: CallbackContext):
    user = update.effective_user
    
    if update.effective_chat.type in ['group', 'supergroup']:
        await update.message.reply_text(
            f"🎮 привет, {user.first_name}! я shteckbet бот.\n"
            f"для игр в этом чате используйте команды:\n"
            f"• кости 10 2 - создать игру\n"
            f"• присоединиться abc123 - войти в игру\n"
            f"• список - активные игры\n\n"
            f"для полного функционала напишите мне в лс 👇",
            reply_to_message_id=update.message.message_id
        )
        return
    
    now = time.time()
    if user.id in db.user_last_activity:
        if now - db.user_last_activity[user.id] < ANTI_SPAM_DELAY:
            return
    db.user_last_activity[user.id] = now
    
    ref_by = None
    auction_id = None
    if context.args:
        for arg in context.args:
            if arg.startswith('auction_'):
                auction_id = arg[8:]
            else:
                try:
                    ref_by = int(arg)
                except ValueError:
                    pass
    
    # anti-fraud ip (заглушка, при реальном использовании нужно брать ip из запроса)
    user_ip = 'unknown'
    db.save_user_ip(user.id, user_ip)
    if db.is_suspicious_activity(user.id, user_ip):
        for admin_id in ADMINS:
            try:
                await context.bot.send_message(
                    admin_id,
                    f"⚠️ <b>fraud alert!</b>\n\n"
                    f"👤 пользователь: {user.first_name} (@{user.username or 'нет'})\n"
                    f"🆔 id: {user.id}\n"
                    f"🌐 ip: {user_ip}\n"
                    f"⚠️ подозрительная активность!",
                    parse_mode='HTML'
                )
            except:
                pass
    
    db.create_user(user.id, user.username or "", user.first_name, ref_by)
    
    if user.id in ADMINS:
        admin_user = db.get_user(user.id)
        if admin_user and admin_user['balance'] < 100:
            db.update_balance(user.id, 100)
            db.add_transaction(user.id, "admin_bonus", 100, details="бонус админу для тестирования")
            logger.info(f"начислено 100$ админу {user.id}")
    
    is_subscribed = True
    if CHECK_SUBSCRIPTION and user.id not in ADMINS:
        try:
            chat_id = CHAT_INVITE_LINK.split('/')[-1]
            member = await context.bot.get_chat_member(chat_id=chat_id, user_id=user.id)
            is_subscribed = member.status in ['member', 'administrator', 'creator']
        except:
            is_subscribed = False
    
    if is_subscribed or user.id in ADMINS:
        db.execute('UPDATE users SET is_subscribed = 1 WHERE user_id = ?', (user.id,))
        welcome_text = f"🎮 <b>добро пожаловать в shteckbet, {user.first_name}!</b>"
        await update.message.reply_text(welcome_text, parse_mode='HTML')
        menu_text = "👇 <b>выберите действие:</b>"
        await update.message.reply_text(menu_text, parse_mode='HTML', reply_markup=get_main_menu())
        if auction_id:
            auction = db.get_auction(auction_id)
            if auction and auction['status'] == 'active':
                await show_auction_bid_menu(update, context, auction_id)
    else:
        text = (
            f"❗ <b>для использования бота необходимо подписаться на наш чат!</b>\n\n"
            f"💬 <b>чат проекта:</b>\n{CHAT_INVITE_LINK}\n\n"
            f"📝 после вступления нажмите кнопку ниже:"
        )
        await update.message.reply_text(text, reply_markup=get_verification_keyboard(), parse_mode='HTML')


async def callback_handler(update: Update, context: CallbackContext):
    query = update.callback_query
    if not query:
        return
    try:
        await query.answer()
    except Exception as e:
        logger.warning(f"ошибка при answer callback: {e}")
    
    data = query.data
    user = query.from_user
    logger.info(f"callback: {data} from user {user.id}")
    db.user_last_activity[user.id] = time.time()
    
    if data.startswith('http'):
        return
    
    try:
        if not data.startswith("confirm_bid_"):
            clear_all_states(context)
        
        # главное меню
        if data == "main_games":
            await handle_games_menu_callback(query, context)
        elif data == "main_profile":
            await handle_profile_menu_callback(query, context)
        elif data == "main_about":
            await handle_about_bot_callback(query, context)
        elif data == "main_support":
            await handle_support_menu_callback(query, context)
        elif data == "back_main":
            await back_to_main_menu(query, context)
        elif data == "back_games":
            await back_to_games_menu(query, context)
        elif data == "back_profile":
            await back_to_profile_menu(query, context)
        elif data == "games_auction":
            await handle_auction_menu_callback(query, context)
        elif data == "profile_referral":
            await handle_referral_callback(query, context)
        elif data == "profile_transfer":
            await handle_transfer_callback(query, context)
        elif data == "profile_deposit":
            await handle_deposit_callback(query, context)
        elif data == "profile_withdraw":
            await handle_withdraw_callback(query, context)
        elif data == "profile_promocodes":
            await handle_promocodes_callback(query, context)
        elif data == "support_write":
            await start_support_ticket(query, context)
        elif data == "cancel_support":
            await cancel_support_ticket(query, context)
        elif data.startswith("auction_bid_"):
            auction_id = data[12:]
            await handle_auction_bid(query, context, auction_id)
        elif data.startswith("confirm_bid_"):
            try:
                rest = data[12:]
                last_underscore = rest.rfind('_')
                if last_underscore == -1:
                    raise ValueError("некорректный формат callback")
                auction_id = rest[:last_underscore]
                bid_amount_str = rest[last_underscore + 1:]
                bid_amount = float(bid_amount_str)
                await process_auction_bid(query, context, auction_id, user.id, bid_amount)
            except (ValueError, IndexError) as e:
                logger.error(f"ошибка парсинга confirm_bid: {e}, data={data}")
                await query.answer("❌ ошибка обработки ставки!", show_alert=True)
        elif data.startswith("cancel_bid_"):
            await safe_edit_message(query, "❌ ставка отменена")
        elif data.startswith("join_"):
            game_id = data[5:]
            await handle_join_button(query, context, game_id)
        elif data.startswith("transfer_confirm_"):
            parts = data.split("_")
            if len(parts) >= 4:
                target_id = int(parts[2])
                amount = float(parts[3])
                await process_transfer(query, context, user.id, target_id, amount)
        elif data == "cancel_transfer":
            await safe_edit_message(query, "❌ перевод отменен")
        elif data.startswith("withdraw_confirm_"):
            parts = data.split("_")
            if len(parts) >= 3:
                amount = float(parts[2])
                await process_withdrawal(query, context, user.id, amount)
        elif data == "cancel_withdraw":
            await safe_edit_message(query, "❌ вывод отменен")
        elif data == "check_payment":
            await check_payment_handler(query, context)
        elif data == "check_subscription":
            await check_subscription_handler(query, context)
        elif data.startswith("admin_"):
            if user.id not in ADMINS:
                await query.answer("❌ нет прав!", show_alert=True)
                return
            if data == "admin_stats":
                await admin_stats(query, context)
            elif data == "admin_create_promo":
                await admin_create_promo(query, context)
            elif data == "admin_withdrawals":
                await admin_withdrawals(query, context)
            elif data == "admin_start_auction":
                await admin_start_auction(query, context)
            elif data == "admin_support":
                await admin_support(query, context)
            elif data == "admin_broadcast":
                await admin_broadcast(query, context)
            elif data == "admin_check_payments":
                await admin_check_payments(query, context)
        elif data.startswith("approve_wd_"):
            if user.id not in ADMINS:
                await query.answer("❌ нет прав!", show_alert=True)
                return
            withdrawal_id = data[11:]
            await approve_withdrawal(query, context, withdrawal_id, user.id)
        elif data.startswith("reject_wd_"):
            if user.id not in ADMINS:
                await query.answer("❌ нет прав!", show_alert=True)
                return
            withdrawal_id = data[10:]
            await reject_withdrawal(query, context, withdrawal_id, user.id)
        else:
            try:
                await query.delete_message()
            except:
                pass
    except Exception as e:
        logger.error(f"ошибка обработки callback {data}: {e}")
        try:
            await query.answer("❌ произошла ошибка!", show_alert=True)
        except:
            pass


# ==================== МЕНЮ ====================
async def handle_games_menu_callback(query, context):
    user_data = db.get_user(query.from_user.id)
    balance = user_data['balance'] + user_data['reserved_balance']
    caption = (
        f"<b>игровое меню</b>\n\n"
        f"💰 <b>доступно для игр:</b> <i>{balance:.2f}{CURRENCY}</i>\n"
        f"🎯 <b>минимальная ставка:</b> {MIN_BET}{CURRENCY}\n\n"
        f"👇 <b>выберите тип игр:</b>"
    )
    try:
        await query.message.reply_photo(
            photo=PHOTO_IDS["games"],
            caption=caption,
            parse_mode='HTML',
            reply_markup=get_games_menu()
        )
        await query.delete_message()
    except Exception as e:
        logger.error(f"ошибка отправки фото игр: {e}")
        await safe_edit_message(query, caption, reply_markup=get_games_menu())

async def handle_profile_menu_callback(query, context):
    user_data = db.get_user(query.from_user.id)
    reg_date = datetime.fromisoformat(user_data['reg_date']).strftime('%d/%m/%Y') if user_data['reg_date'] else "неизвестно"
    caption = (
        f"<b>профиль</b>\n\n"
        f"🆔 <b>ваш id:</b> <code>{user_data['user_id']}</code>\n"
        f"💰 <b>текущий баланс:</b> <i>{user_data['balance']:.2f}{CURRENCY}</i>\n"
        f"🔒 <b>в играх:</b> <i>{user_data['reserved_balance']:.2f}{CURRENCY}</i>\n"
        f"🕰️ <b>дата регистрации:</b> {reg_date}\n\n"
        f"👇 <b>выберите действие:</b>"
    )
    try:
        await query.message.reply_photo(
            photo=PHOTO_IDS["profile"],
            caption=caption,
            parse_mode='HTML',
            reply_markup=get_profile_menu()
        )
        await query.delete_message()
    except Exception as e:
        logger.error(f"ошибка отправки фото профиля: {e}")
        await safe_edit_message(query, caption, reply_markup=get_profile_menu())

async def handle_about_bot_callback(query, context):
    caption = (
        "<b>shteckbet casino</b>\n\n"
        "📊 <b>статистика:</b>\n"
        "🌐 работаем: 1 день\n\n"
        "👨‍💻 <b>администрация:</b>\n"
        "├ технический специалист\n"
        "└ администратор проекта"
    )
    try:
        await query.message.reply_photo(
            photo=PHOTO_IDS["bot"],
            caption=caption,
            parse_mode='HTML',
            reply_markup=get_about_menu()
        )
        await query.delete_message()
    except Exception as e:
        logger.error(f"ошибка отправки фото бота: {e}")
        await safe_edit_message(query, caption, reply_markup=get_about_menu())

async def handle_support_menu_callback(query, context):
    text = (
        f"<b>техническая поддержка</b>\n\n"
        f"📝 опишите вашу проблему или вопрос:\n\n"
        f"💬 администратор ответит вам в лс\n\n"
        f"👇 нажмите кнопку ниже чтобы написать:"
    )
    await safe_edit_message(query, text, reply_markup=get_support_menu())

async def handle_auction_menu_callback(query, context):
    caption = (
        "<b>аукцион</b>\n\n"
        "аукцион - игра, в которой победит сильнейший!\n\n"
        "🔥 готов идти на победу? тогда вперёд!\n\n"
        "<b>правила:</b>\n"
        f"• стартовая ставка от {MIN_BET}{CURRENCY}\n"
        "• повышение до 10$ за раз\n"
        "• таймер +10 мин после ставки\n\n"
        f"💬 <b>канал аукциона:</b> {AUCTION_CHANNEL}"
    )
    try:
        await query.message.reply_photo(
            photo=PHOTO_IDS["auction"],
            caption=caption,
            parse_mode='HTML',
            reply_markup=get_auction_menu()
        )
        await query.delete_message()
    except Exception as e:
        logger.error(f"ошибка отправки фото аукциона: {e}")
        await safe_edit_message(query, caption, reply_markup=get_auction_menu())

async def handle_referral_callback(query, context):
    user_data = db.get_user(query.from_user.id)
    ref_link = f"https://t.me/ShteckBetBot?start={user_data['user_id']}"
    text = (
        f"<b>партнёрская программа</b>\n\n"
        f"💎 <b>вы получаете:</b>\n"
        f"• {REFERRAL_BONUS}{CURRENCY} за каждого приглашенного\n"
        f"• {REFERRAL_PERCENT*100}% от каждого депозита реферала\n\n"
        f"🔗 <b>ваша ссылка для приглашений:</b>\n"
        f"<code>{ref_link}</code>\n\n"
        f"📊 <b>статистика:</b>\n"
        f"├ приглашено: {user_data['ref_count']} человек\n"
        f"└ заработано: <i>{user_data['ref_earned']:.2f}{CURRENCY}</i>"
    )
    await safe_edit_message(query, text, reply_markup=get_back_button("back_profile"))

async def handle_transfer_callback(query, context):
    clear_all_states(context)
    context.user_data['awaiting_transfer'] = True
    user_data = db.get_user(query.from_user.id)
    text = (
        f"<b>передача средств</b>\n\n"
        f"💰 <b>ваш баланс:</b> <i>{user_data['balance']:.2f}{CURRENCY}</i>\n"
        f"💵 <b>минимальная передача:</b> 1{CURRENCY}\n\n"
        f"📝 <b>введите id пользователя и сумму через пробел:</b>\n"
        f"пример: <code>123456789 10</code>"
    )
    await safe_edit_message(query, text, reply_markup=get_back_button("back_profile"))

async def handle_deposit_callback(query, context):
    clear_all_states(context)
    context.user_data['awaiting_deposit'] = True
    user_data = db.get_user(query.from_user.id)
    text = (
        f"<b>пополнение баланса</b>\n\n"
        f"💰 <b>ваш текущий баланс:</b> <i>{user_data['balance']:.2f}{CURRENCY}</i>\n"
        f"💵 <b>минимальное пополнение:</b> {MIN_DEPOSIT}{CURRENCY}\n"
        f"📈 <b>максимальное в день:</b> {MAX_DEPOSIT_PER_DAY}{CURRENCY}\n\n"
        f"📝 <b>введите сумму в {CURRENCY} для пополнения:</b>"
    )
    await safe_edit_message(query, text, reply_markup=get_back_button("back_profile"))

async def handle_withdraw_callback(query, context):
    clear_all_states(context)
    context.user_data['awaiting_withdraw'] = True
    user_data = db.get_user(query.from_user.id)
    if user_data['balance'] < MIN_WITHDRAW:
        await query.answer(
            f"❌ недостаточно средств!\n\n"
            f"💰 ваш баланс: <i>{user_data['balance']:.2f}{CURRENCY}</i>\n"
            f"💵 минимальный вывод: {MIN_WITHDRAW}{CURRENCY}",
            show_alert=True
        )
        return
    text = (
        f"<b>вывод средств</b>\n\n"
        f"💰 <b>доступно для вывода:</b> <i>{user_data['balance']:.2f}{CURRENCY}</i>\n"
        f"💵 <b>минимальный вывод:</b> {MIN_WITHDRAW}{CURRENCY}\n"
        f"⏳ вывод обрабатывается вручную администратором\n\n"
        f"📝 <b>введите сумму в {CURRENCY} для вывода:</b>"
    )
    await safe_edit_message(query, text, reply_markup=get_back_button("back_profile"))

async def handle_promocodes_callback(query, context):
    clear_all_states(context)
    context.user_data['awaiting_promocode'] = True
    text = (
        f"<b>промокоды</b>\n\n"
        f"🎁 активируйте промокод и получите бонус!\n\n"
        f"📝 <b>введите промокод:</b>"
    )
    await safe_edit_message(query, text, reply_markup=get_back_button("back_profile"))

async def back_to_main_menu(query, context):
    try:
        menu_text = "👇 <b>выберите действие:</b>"
        await safe_edit_message(query, menu_text, reply_markup=get_main_menu())
    except Exception as e:
        logger.error(f"ошибка возврата в главное меню: {e}")
        try:
            await query.message.reply_text(menu_text, parse_mode='HTML', reply_markup=get_main_menu())
            await query.delete_message()
        except Exception as e2:
            logger.error(f"ошибка отправки нового сообщения: {e2}")

async def back_to_games_menu(query, context):
    user_data = db.get_user(query.from_user.id)
    balance = user_data['balance'] + user_data['reserved_balance']
    caption = (
        f"<b>игровое меню</b>\n\n"
        f"💰 <b>доступно для игр:</b> <i>{balance:.2f}{CURRENCY}</i>\n"
        f"🎯 <b>минимальная ставка:</b> {MIN_BET}{CURRENCY}\n\n"
        f"👇 <b>выберите тип игр:</b>"
    )
    try:
        await safe_edit_message(query, caption, reply_markup=get_games_menu())
    except Exception as e:
        logger.error(f"ошибка возврата в меню игр при редактировании: {e}")
        try:
            await query.message.reply_photo(
                photo=PHOTO_IDS["games"],
                caption=caption,
                parse_mode='HTML',
                reply_markup=get_games_menu()
            )
            await query.delete_message()
        except Exception as e2:
            logger.error(f"ошибка отправки фото игр: {e2}")

async def back_to_profile_menu(query, context):
    user_data = db.get_user(query.from_user.id)
    reg_date = datetime.fromisoformat(user_data['reg_date']).strftime('%d/%m/%Y') if user_data['reg_date'] else "неизвестно"
    caption = (
        f"<b>профиль</b>\n\n"
        f"🆔 <b>ваш id:</b> <code>{user_data['user_id']}</code>\n"
        f"💰 <b>текущий баланс:</b> <i>{user_data['balance']:.2f}{CURRENCY}</i>\n"
        f"🔒 <b>в играх:</b> <i>{user_data['reserved_balance']:.2f}{CURRENCY}</i>\n"
        f"🕰️ <b>дата регистрации:</b> {reg_date}\n\n"
        f"👇 <b>выберите действие:</b>"
    )
    try:
        await safe_edit_message(query, caption, reply_markup=get_profile_menu())
    except Exception as e:
        logger.error(f"ошибка возврата в профиль при редактировании: {e}")
        try:
            await query.message.reply_photo(
                photo=PHOTO_IDS["profile"],
                caption=caption,
                parse_mode='HTML',
                reply_markup=get_profile_menu()
            )
            await query.delete_message()
        except Exception as e2:
            logger.error(f"ошибка отправки фото профиля: {e2}")


# ==================== АУКЦИОНЫ ====================
async def show_auction_bid_menu(update: Update, context: CallbackContext, auction_id: str):
    auction = db.get_auction(auction_id)
    if not auction or auction['status'] != 'active':
        await update.message.reply_text("❌ аукцион не найден или не активен")
        return
    try:
        end_time = datetime.fromisoformat(auction['end_time'])
        if datetime.now() > end_time:
            await update.message.reply_text("❌ время аукциона истекло")
            return
    except:
        await update.message.reply_text("❌ ошибка проверки аукциона")
        return
    time_left = end_time - datetime.now()
    if time_left.total_seconds() < 0:
        time_left = timedelta(0)
    hours, remainder = divmod(int(time_left.total_seconds()), 3600)
    minutes, seconds = divmod(remainder, 60)
    time_str = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    leader_name = auction['current_bidder_name'] or "-"
    if auction['current_bidder_username']:
        leader_name = f"@{auction['current_bidder_username']}"
    message_text = (
        f"<b>аукцион</b>\n\n"
        f"📦 <b>лот:</b> {auction['item_name']}\n"
        f"💰 <b>текущая цена:</b> {auction['current_price']:.0f}$\n"
        f"🕰️ <b>до конца:</b> {time_str}\n"
        f"👑 <b>текущий лидер:</b> {leader_name}\n\n"
        f"👇 нажмите кнопку чтобы сделать ставку:"
    )
    await update.message.reply_text(message_text, parse_mode='HTML', reply_markup=get_auction_bid_keyboard(auction_id))

async def handle_auction_bid(query, context, auction_id: str):
    clear_all_states(context)
    context.user_data['awaiting_auction_bid'] = auction_id
    auction = db.get_auction(auction_id)
    if not auction or auction['status'] != 'active':
        await safe_edit_message(query, "❌ аукцион не активен")
        context.user_data.pop('awaiting_auction_bid', None)
        return
    try:
        end_time = datetime.fromisoformat(auction['end_time'])
        if datetime.now() > end_time:
            await safe_edit_message(query, "❌ время аукциона истекло")
            context.user_data.pop('awaiting_auction_bid', None)
            return
    except:
        await safe_edit_message(query, "❌ ошибка проверки аукциона")
        context.user_data.pop('awaiting_auction_bid', None)
        return
    user = query.from_user
    user_data = db.get_user(user.id)
    if not user_data:
        await safe_edit_message(query, "❌ сначала зарегистрируйтесь в боте")
        context.user_data.pop('awaiting_auction_bid', None)
        return
    min_bid = auction['current_price'] + MIN_AUCTION_STEP
    await safe_edit_message(
        query,
        f"<b>введите сумму ставки на аукцион</b>\n\n"
        f"📦 <b>лот:</b> {auction['item_name']}\n"
        f"💰 <b>текущая цена:</b> {auction['current_price']:.0f}$\n"
        f"📈 <b>минимальная ставка:</b> {min_bid:.0f}$\n"
        f"💳 <b>ваш баланс:</b> <i>{user_data['balance']:.2f}$</i>\n\n"
        f"🔢 <b>отправьте число</b> (например: {min_bid + 10}):"
    )

async def process_auction_bid(query, context, auction_id: str, user_id: int, bid_amount: float):
    logger.info(f"обработка ставки: аукцион={auction_id}, пользователь={user_id}, сумма={bid_amount}")
    auction = db.active_auctions.get(auction_id) or db.get_auction(auction_id)
    if not auction or auction.get('status') != 'active':
        await safe_edit_message(query, "❌ аукцион не активен")
        return
    try:
        end_time = datetime.fromisoformat(auction['end_time'])
        if datetime.now() > end_time:
            await finish_auction(auction_id, context)
            await safe_edit_message(query, "❌ время аукциона истекло")
            return
    except:
        await safe_edit_message(query, "❌ ошибка проверки аукциона")
        return
    min_bid = auction['current_price'] + MIN_AUCTION_STEP
    if bid_amount < min_bid:
        await safe_edit_message(query, f"❌ ставка должна быть не менее {min_bid:.0f}$")
        return
    user_data = db.get_user(user_id)
    if not user_data or user_data['balance'] < bid_amount:
        await safe_edit_message(query, f"❌ недостаточно средств! нужно: {bid_amount:.0f}$")
        return
    
    # списываем деньги сразу
    db.update_balance(user_id, -bid_amount)
    db.add_transaction(user_id, "auction_bid", -bid_amount, details=f"ставка на аукцион {auction_id}")
    
    # предыдущий лидер теряет деньги
    if auction['current_bidder_id'] and auction['current_bidder_id'] != 0:
        lost_amount = auction['current_price']
        db.add_transaction(auction['current_bidder_id'], "auction_loss", -lost_amount, details=f"проигрыш аукциона {auction_id}")
        logger.info(f"игрок {auction['current_bidder_id']} потерял {lost_amount}$ на аукционе")
        try:
            await context.bot.send_message(
                auction['current_bidder_id'],
                f"❌ <b>вашу ставку перебили!</b>\n\n"
                f"📦 <b>лот:</b> {auction['item_name']}\n"
                f"💰 <b>ваша ставка:</b> {lost_amount:.0f}$\n"
                f"💸 <b>сумма не возвращается</b> - вы проиграли аукцион",
                parse_mode='HTML'
            )
        except:
            pass
    
    # новый лидер
    new_end_time = datetime.now() + timedelta(minutes=AUCTION_EXTENSION_MINUTES)
    db.execute(
        '''UPDATE auctions SET 
           current_price = ?, 
           current_bidder_id = ?, 
           current_bidder_name = ?, 
           current_bidder_username = ?,
           bid_count = bid_count + 1,
           end_time = ?,
           last_bid_at = ?
           WHERE auction_id = ?''',
        (bid_amount, user_id, query.from_user.first_name, query.from_user.username or "",
         new_end_time.isoformat(), datetime.now().isoformat(), auction_id)
    )
    
    # обновляем кэш
    auction['current_price'] = bid_amount
    auction['current_bidder_id'] = user_id
    auction['current_bidder_name'] = query.from_user.first_name
    auction['current_bidder_username'] = query.from_user.username or ""
    auction['bid_count'] += 1
    auction['end_time'] = new_end_time.isoformat()
    auction['last_bid_at'] = datetime.now().isoformat()
    db.active_auctions[auction_id] = auction
    db.add_auction_bid(auction_id, user_id, bid_amount)
    
    await safe_edit_message(
        query,
        f"✅ <b>ваша ставка принята!</b>\n\n"
        f"💰 <b>сумма:</b> {bid_amount:.0f}$\n"
        f"📦 <b>лот:</b> {auction['item_name']}\n"
        f"🕰️ таймер продлен на {AUCTION_EXTENSION_MINUTES} минут"
    )
    
    # уведомление в канал о новой ставке
    try:
        user = query.from_user
        username = f"@{user.username}" if user.username else user.first_name
        await context.bot.send_message(
            chat_id=AUCTION_CHANNEL,
            text=f"📣 <b>новая ставка!</b>\n\n"
                 f"<b>{username}</b> поставил <b>{bid_amount:.0f}$</b> на лот \"{auction['item_name']}\"\n"
                 f"<b>текущая цена:</b> {bid_amount:.0f}$",
            parse_mode='HTML'
        )
    except Exception as e:
        logger.error(f"ошибка отправки уведомления о ставке: {e}")
    
    await update_auction_message(auction_id, context)

async def update_auction_message(auction_id: str, context: CallbackContext):
    try:
        auction = db.get_auction(auction_id)
        if not auction or not auction.get('channel_message_id'):
            return
        message_id = auction['channel_message_id']
        if not message_id or not message_id.isdigit():
            return
        try:
            end_time = datetime.fromisoformat(auction['end_time'])
            time_left = end_time - datetime.now()
            if time_left.total_seconds() <= 0:
                await finish_auction(auction_id, context)
                return
            hours, remainder = divmod(int(time_left.total_seconds()), 3600)
            minutes, seconds = divmod(remainder, 60)
            time_str = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
            leader_name = auction['current_bidder_name'] or "-"
            if auction['current_bidder_username']:
                leader_name = f"{leader_name} (@{auction['current_bidder_username']})"
            message_text = (
                f"👨🏻‍⚖️ <b>аукцион начался</b>\n\n"
                f"<b>лот:</b> {auction['item_name']}\n"
                f"<b>текущая цена:</b> {auction['current_price']:.0f}$\n"
                f"🕰️ <b>до конца:</b> {time_str}\n"
                f"<b>лидер:</b> {leader_name}\n\n"
                f"<b>победитель получает:</b> {auction['item_name']}"
            )
            try:
                await context.bot.edit_message_text(
                    chat_id=AUCTION_CHANNEL,
                    message_id=int(message_id),
                    text=message_text,
                    parse_mode='HTML',
                    reply_markup=get_auction_message_keyboard(auction_id)
                )
            except Exception as edit_error:
                if "not modified" not in str(edit_error) and "Message_id_invalid" not in str(edit_error):
                    logger.error(f"ошибка обновления сообщения аукциона {auction_id}: {edit_error}")
        except Exception as e:
            logger.error(f"ошибка в update_auction_message для {auction_id}: {e}")
    except Exception as e:
        logger.error(f"критическая ошибка в update_auction_message: {e}")

async def finish_auction(auction_id: str, context: CallbackContext):
    try:
        auction = db.get_auction(auction_id)
        if not auction:
            return
        db.execute("UPDATE auctions SET status = 'finished' WHERE auction_id = ?", (auction_id,))
        if auction_id in db.active_auctions:
            del db.active_auctions[auction_id]
        if auction['current_bidder_id']:
            winner_id = auction['current_bidder_id']
            final_price = auction['current_price']
            commission = final_price * COMMISSION_AUCTION
            winner_prize = final_price - commission
            db.execute(
                '''UPDATE auctions SET winner_id = ?, winner_prize = ?, commission = ? 
                   WHERE auction_id = ?''',
                (winner_id, winner_prize, commission, auction_id)
            )
            try:
                await context.bot.send_message(
                    winner_id,
                    f"🏆 <b>поздравляем! вы выиграли аукцион!</b>\n\n"
                    f"📦 <b>лот:</b> {auction['item_name']}\n"
                    f"💰 <b>ваша ставка:</b> {final_price:.0f}$\n"
                    f"💸 сумма списана с вашего баланса\n\n"
                    f"📞 свяжитесь с администратором для получения лота",
                    parse_mode='HTML'
                )
            except Exception as e:
                logger.error(f"ошибка отправки уведомления победителю {winner_id}: {e}")
            if auction.get('channel_message_id'):
                winner_name = auction['current_bidder_name'] or "-"
                if auction['current_bidder_username']:
                    winner_name = f"{winner_name} (@{auction['current_bidder_username']})"
                final_text = (
                    f"👨🏻‍⚖️ <b>аукцион завершён</b>\n\n"
                    f"<b>лот:</b> {auction['item_name']}\n"
                    f"<b>финальная цена:</b> {final_price:.0f}$\n"
                    f"<b>победитель:</b> {winner_name}\n"
                    f"<b>победитель получает:</b> {auction['item_name']}"
                )
                try:
                    await context.bot.edit_message_text(
                        chat_id=AUCTION_CHANNEL,
                        message_id=int(auction['channel_message_id']),
                        text=final_text,
                        parse_mode='HTML'
                    )
                except Exception as e:
                    logger.error(f"ошибка обновления сообщения при завершении аукциона: {e}")
        else:
            if auction.get('channel_message_id'):
                final_text = (
                    f"❌ <b>аукцион завершён</b>\n\n"
                    f"<b>лот:</b> {auction['item_name']}\n"
                    f"<b>стартовая цена:</b> {auction['start_price']:.0f}$\n"
                    f"<b>ставок сделано:</b> {auction['bid_count']}\n\n"
                    f"😔 нет победителя"
                )
                try:
                    await context.bot.edit_message_text(
                        chat_id=AUCTION_CHANNEL,
                        message_id=int(auction['channel_message_id']),
                        text=final_text,
                        parse_mode='HTML'
                    )
                except Exception as e:
                    logger.error(f"ошибка обновления сообщения при завершении аукциона без победителя: {e}")
        logger.info(f"аукцион {auction_id} завершен")
    except Exception as e:
        logger.error(f"ошибка завершения аукциона {auction_id}: {e}")

async def send_auction_to_channel(context: CallbackContext, auction_id: str):
    auction = db.get_auction(auction_id)
    if not auction:
        return None
    if auction['status'] == 'active':
        db.active_auctions[auction_id] = auction
    try:
        end_time = datetime.fromisoformat(auction['end_time'])
        time_left = end_time - datetime.now()
        if time_left.total_seconds() < 0:
            time_left = timedelta(0)
        hours, remainder = divmod(int(time_left.total_seconds()), 3600)
        minutes, seconds = divmod(remainder, 60)
        time_str = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
        leader_name = auction['current_bidder_name'] or "-"
        if auction['current_bidder_username']:
            leader_name = f"{leader_name} (@{auction['current_bidder_username']})"
        message_text = (
            f"👨🏻‍⚖️ <b>аукцион начался</b>\n\n"
            f"<b>лот:</b> {auction['item_name']}\n"
            f"<b>текущая цена:</b> {auction['current_price']:.0f}$\n"
            f"🕰️ <b>до конца:</b> {time_str}\n"
            f"<b>лидер:</b> {leader_name}\n\n"
            f"<b>победитель получает:</b> {auction['item_name']}"
        )
        message = await context.bot.send_message(
            chat_id=AUCTION_CHANNEL,
            text=message_text,
            parse_mode='HTML',
            reply_markup=get_auction_message_keyboard(auction_id)
        )
        db.execute("UPDATE auctions SET channel_message_id = ? WHERE auction_id = ?", (str(message.message_id), auction_id))
        if auction_id in db.active_auctions:
            db.active_auctions[auction_id]['channel_message_id'] = str(message.message_id)
        asyncio.create_task(auction_countdown(auction_id, context))
        return message.message_id
    except Exception as e:
        logger.error(f"ошибка отправки аукциона в канал: {e}")
        return None

async def auction_countdown(auction_id: str, context: CallbackContext):
    while True:
        auction = db.get_auction(auction_id)
        if not auction or auction['status'] != 'active':
            break
        try:
            end_time = datetime.fromisoformat(auction['end_time'])
            if datetime.now() >= end_time:
                await finish_auction(auction_id, context)
                break
            await update_auction_message(auction_id, context)
            await asyncio.sleep(60)
        except Exception as e:
            logger.error(f"ошибка в таймере аукциона {auction_id}: {e}")
            break


# ==================== ИГРЫ В ЧАТЕ (С ЭМОДЗИ ОТ ИГРОКОВ) ====================
async def handle_game_creation(update: Update, context: CallbackContext, text: str):
    user = update.effective_user
    text_lower = text.lower().strip()
    parts = text_lower.split()
    game_name = parts[0]
    user_data = db.get_user(user.id)
    if not user_data:
        await update.message.reply_text("❌ сначала зарегистрируйтесь через /start")
        return
    if CHECK_SUBSCRIPTION and not user_data['is_subscribed'] and user.id not in ADMINS:
        await update.message.reply_text("❌ для игры необходимо подписаться на чат")
        return
    try:
        bet = float(parts[1])
        if bet < MIN_BET:
            await update.message.reply_text(f"❌ минимальная ставка: {MIN_BET}{CURRENCY}")
            return
        if bet > MAX_BET:
            await update.message.reply_text(f"❌ максимальная ставка: {MAX_BET}{CURRENCY}")
            return
        players_count = AVAILABLE_GAMES[game_name]["min_players"]
        if len(parts) >= 3:
            try:
                requested_players = int(parts[2])
                max_players = AVAILABLE_GAMES[game_name]["max_players"]
                players_count = max(2, min(requested_players, max_players))
            except ValueError:
                pass
        if user_data['balance'] < bet:
            await update.message.reply_text(
                f"❌ недостаточно средств!\n💰 <b>ваш баланс:</b> <i>{user_data['balance']:.2f}{CURRENCY}</i>\n💸 <b>требуется:</b> {bet}{CURRENCY}",
                parse_mode='HTML'
            )
            return
        # списываем сразу
        db.update_balance(user.id, -bet)
        db.add_transaction(user.id, "game_bet", -bet, details=f"ставка на {game_name}")
        game_id = f"{game_name}_{user.id}_{int(datetime.now().timestamp())}"
        db.create_game(game_id, game_name, bet, user.id, players_count, update.message.chat_id)
        emoji = AVAILABLE_GAMES[game_name]["emoji"]
        player_name = f"@{user.username}" if user.username else user.first_name
        game_text = f"{emoji} <b>{game_name}</b>\n\n1️⃣ {player_name}\n"
        for i in range(2, players_count + 1):
            game_text += f"{i}️⃣ ...ожидание...\n"
        game_text += f"\n💰 <b>ставка:</b> {bet:.2f}{CURRENCY}"
        keyboard = [[InlineKeyboardButton(f"присоединиться ({players_count} игроков)", callback_data=f"join_{game_id}")]]
        message = await update.message.reply_text(game_text, parse_mode='HTML', reply_markup=InlineKeyboardMarkup(keyboard))
        db.active_games[game_id]['chat_message_id'] = message.message_id
        logger.info(f"создана игра {game_id} на {players_count} игроков")
    except ValueError:
        await update.message.reply_text("❌ неверный формат!\nпример: кости 10 3 (3 игрока)")
    except Exception as e:
        logger.error(f"ошибка создания игры: {e}")
        await update.message.reply_text("❌ ошибка при создании игры")

async def handle_join_button(query, context, game_id: str):
    try:
        chat = query.message.chat
        is_group = chat.type in ['group', 'supergroup']
        user = query.from_user
        if is_group:
            try:
                await query.answer()
            except:
                pass
        else:
            await query.answer("🔄 обработка...")
        game = db.get_game(game_id)
        if not game:
            if is_group:
                try:
                    await context.bot.send_message(chat_id=chat.id, text=f"❌ игра #{game_id[-6:]} не найдена", reply_to_message_id=query.message.message_id)
                except:
                    pass
            else:
                await query.answer("❌ игра не найдена", show_alert=True)
            return
        if game['status'] != 'waiting':
            if is_group:
                try:
                    await context.bot.send_message(chat_id=chat.id, text=f"❌ игра #{game_id[-6:]} уже началась или завершена", reply_to_message_id=query.message.message_id)
                except:
                    pass
            else:
                await query.answer("❌ игра уже началась или завершена", show_alert=True)
            return
        user_data = db.get_user(user.id)
        if not user_data:
            if is_group:
                try:
                    await context.bot.send_message(chat_id=chat.id, text=f"❌ {user.first_name}, сначала зарегистрируйтесь через /start в лс", reply_to_message_id=query.message.message_id)
                except:
                    pass
            else:
                await query.answer("❌ сначала зарегистрируйтесь", show_alert=True)
            return
        if user.id in game['players']:
            if is_group:
                try:
                    await context.bot.send_message(chat_id=chat.id, text=f"❌ {user.first_name}, вы уже в этой игре", reply_to_message_id=query.message.message_id)
                except:
                    pass
            else:
                await query.answer("❌ вы уже в игре", show_alert=True)
            return
        if user_data['balance'] < game['bet']:
            if is_group:
                try:
                    await context.bot.send_message(chat_id=chat.id, text=f"❌ {user.first_name}, недостаточно средств!\n💰 <b>нужно:</b> {game['bet']}{CURRENCY}\n💳 <b>баланс:</b> <i>{user_data['balance']:.2f}{CURRENCY}</i>", reply_to_message_id=query.message.message_id, parse_mode='HTML')
                except:
                    pass
            else:
                await query.answer(f"❌ недостаточно средств! нужно: {game['bet']}{CURRENCY}", show_alert=True)
            return
        current_players = sum(1 for p in game['players'] if p != 0)
        if current_players >= game['players_count']:
            if is_group:
                try:
                    await context.bot.send_message(chat_id=chat.id, text=f"❌ игра #{game_id[-6:]} уже заполнена", reply_to_message_id=query.message.message_id)
                except:
                    pass
            else:
                await query.answer("❌ игра уже заполнена", show_alert=True)
            return
        # списываем сразу
        db.update_balance(user.id, -game['bet'])
        db.add_transaction(user.id, "game_bet", -game['bet'], details=f"ставка на {game['game_type']}")
        db.join_game(game_id, user.id)
        if is_group:
            try:
                await context.bot.send_message(chat_id=chat.id, text=f"✅ {user.first_name} присоединился(ась) к игре #{game_id[-6:]}", reply_to_message_id=query.message.message_id)
            except:
                pass
        else:
            await query.answer("✅ вы присоединились к игре", show_alert=True)
        await update_game_message_with_join(game_id, context, user)
        game = db.get_game(game_id)
        current_players = sum(1 for p in game['players'] if p != 0)
        if current_players == game['players_count']:
            await start_and_finish_game(game_id, context)
    except Exception as e:
        logger.error(f"ошибка присоединения к игре: {e}")
        try:
            chat = query.message.chat
            if chat.type in ['group', 'supergroup']:
                await context.bot.send_message(chat_id=chat.id, text=f"❌ ошибка присоединения: {str(e)[:100]}", reply_to_message_id=query.message.message_id)
            else:
                await query.answer("❌ ошибка присоединения к игре", show_alert=True)
        except:
            pass

async def update_game_message_with_join(game_id: str, context: CallbackContext, new_player):
    game = db.get_game(game_id)
    if not game or not game.get('chat_message_id'):
        return
    players = []
    for player_id in game['players']:
        if player_id != 0:
            try:
                user_obj = await context.bot.get_chat(player_id)
                if user_obj.username:
                    players.append(f"@{user_obj.username}")
                else:
                    players.append(user_obj.first_name)
            except:
                players.append(f"игрок {player_id}")
    emoji = AVAILABLE_GAMES.get(game['game_type'], {}).get("emoji", "🎲")
    game_text = f"{emoji} <b>{game['game_type']}</b>\n\n"
    for i, player_name in enumerate(players, 1):
        game_text += f"{i}️⃣ {player_name}\n"
    for i in range(len(players) + 1, game['players_count'] + 1):
        game_text += f"{i}️⃣ ...ожидание...\n"
    game_text += f"\n💰 <b>ставка:</b> {game['bet']:.2f}{CURRENCY}"
    if len(players) < game['players_count']:
        reply_markup = InlineKeyboardMarkup([[InlineKeyboardButton(f"присоединиться ({game['players_count'] - len(players)} мест)", callback_data=f"join_{game_id}")]])
    else:
        reply_markup = None
    try:
        await context.bot.edit_message_text(chat_id=game.get('chat_id'), message_id=int(game['chat_message_id']), text=game_text, parse_mode='HTML', reply_markup=reply_markup)
    except Exception as e:
        logger.error(f"ошибка обновления сообщения: {e}")

async def start_and_finish_game(game_id: str, context: CallbackContext):
    db.start_game(game_id)
    game = db.get_game(game_id)
    if game_id in db.active_games:
        db.active_games[game_id]['status'] = 'waiting_answers'
        db.active_games[game_id]['answers'] = {}
    emoji_map = {"кости":"🎲","дартс":"🎯","футбол":"⚽","боулинг":"🎳","слоты":"🎰","баскетбол":"🏀"}
    game_emoji = emoji_map.get(game['game_type'], "🎮")
    players_list = []
    for player_id in game['players']:
        if player_id != 0:
            try:
                player = await context.bot.get_chat(player_id)
                name = f"@{player.username}" if player.username else player.first_name
                players_list.append(f"├ {name}")
            except:
                players_list.append(f"├ игрок {player_id}")
    total_pot = game['bet'] * game['players_count']
    chat_text = (
        f"{game_emoji} <b>игра началась!</b>\n\n"
        f"👥 <b>игроки:</b>\n" + "\n".join(players_list) +
        f"\n\n💰 <b>банк:</b> {total_pot:.2f}{CURRENCY}\n"
        f"🎯 <b>правила:</b>\n"
    )
    if game['game_type'] == "кости":
        chat_text += f"кидайте {game_emoji} — у кого больше, тот победил!"
    elif game['game_type'] == "дартс":
        chat_text += f"кидайте {game_emoji} — у кого больше (ближе к 6), тот победил!"
    elif game['game_type'] == "футбол":
        chat_text += f"кидайте {game_emoji} — кто выбросит 1 (гол), тот победил!\nесли никто не забьёт — побеждает тот, у кого меньше!"
    elif game['game_type'] == "боулинг":
        chat_text += f"кидайте {game_emoji} — у кого больше (сбитых кеглей), тот победил!"
    elif game['game_type'] == "слоты":
        chat_text += f"кидайте {game_emoji} — у кого больше (выигрышная комбинация), тот победил!"
    elif game['game_type'] == "баскетбол":
        chat_text += f"кидайте {game_emoji} — кто выбросит 4 или 5 (попадание), тот победил!\nесли никто не попадёт — побеждает тот, у кого больше!"
    chat_text += f"\n\n👇 <b>кидайте {game_emoji} в ответ на это сообщение!</b>"
    await context.bot.send_message(game['chat_id'], chat_text, parse_mode='HTML')
    for player_id in game['players']:
        if player_id != 0:
            try:
                await context.bot.send_message(
                    player_id,
                    f"{game_emoji} <b>игра началась!</b>\n\n"
                    f"🎮 <b>игра:</b> {game['game_type']}\n"
                    f"💰 <b>ставка:</b> {game['bet']:.2f}{CURRENCY}\n"
                    f"👥 <b>игроков:</b> {game['players_count']}\n\n"
                    f"👇 <b>кидайте {game_emoji} в ответ на это сообщение!</b>",
                    parse_mode='HTML'
                )
            except Exception as e:
                logger.error(f"не удалось отправить сообщение игроку {player_id}: {e}")

async def handle_game_emoji(update: Update, context: CallbackContext):
    user = update.effective_user
    text = update.message.text.strip()
    active_game = None
    game_id = None
    for gid, game in db.active_games.items():
        if game.get('status') == 'waiting_answers':
            if user.id in game.get('players', []):
                active_game = game
                game_id = gid
                break
    if not active_game:
        return
    if user.id in active_game.get('answers', {}):
        await update.message.reply_text("⏳ вы уже кинули! ждите остальных...")
        return
    emoji_map = {"кости":"🎲","дартс":"🎯","футбол":"⚽","боулинг":"🎳","слоты":"🎰","баскетбол":"🏀"}
    game_type = active_game['game_type']
    expected_emoji = emoji_map.get(game_type)
    if not expected_emoji or text != expected_emoji:
        await update.message.reply_text(f"❌ нужно кинуть {expected_emoji}!")
        return
    if game_type in ["футбол", "баскетбол"]:
        result = random.randint(1, 5)
    elif game_type == "слоты":
        result = random.randint(1, 64)
    else:
        result = random.randint(1, 6)
    active_game['answers'][user.id] = result
    await update.message.reply_text(f"✅ {expected_emoji} {result}!")
    players_count = len([p for p in active_game['players'] if p != 0])
    if len(active_game['answers']) >= players_count:
        await calculate_winner_from_answers(game_id, context)

async def calculate_winner_from_answers(game_id: str, context: CallbackContext):
    game = db.active_games.get(game_id)
    if not game:
        return
    answers = game.get('answers', {})
    game_type = game['game_type']
    winners = []
    if game_type == "кости":
        max_score = max(answers.values())
        winners = [uid for uid, score in answers.items() if score == max_score]
    elif game_type == "дартс":
        max_score = max(answers.values())
        winners = [uid for uid, score in answers.items() if score == max_score]
    elif game_type == "футбол":
        goal_scorers = [uid for uid, score in answers.items() if score == 1]
        if goal_scorers:
            winners = goal_scorers
        else:
            min_score = min(answers.values())
            winners = [uid for uid, score in answers.items() if score == min_score]
    elif game_type == "боулинг":
        max_score = max(answers.values())
        winners = [uid for uid, score in answers.items() if score == max_score]
    elif game_type == "слоты":
        max_score = max(answers.values())
        winners = [uid for uid, score in answers.items() if score == max_score]
    elif game_type == "баскетбол":
        scored_players = [uid for uid, score in answers.items() if score in [4, 5]]
        if scored_players:
            max_score = max([answers[uid] for uid in scored_players])
            winners = [uid for uid in scored_players if answers[uid] == max_score]
        else:
            max_score = max(answers.values())
            winners = [uid for uid, score in answers.items() if score == max_score]
    total_pot = game['bet'] * game['players_count']
    commission = total_pot * COMMISSION_GAME
    db.execute("UPDATE games SET dice_values = ? WHERE game_id = ?", (json.dumps(answers), game_id))
    if len(winners) > 1:
        prize_per_winner = (total_pot - commission) / len(winners)
        for winner_id in winners:
            db.update_balance(winner_id, prize_per_winner)
            db.add_transaction(winner_id, "game_win", prize_per_winner, details=f"выигрыш в {game_type} (ничья)")
            db.execute('UPDATE users SET total_wins = total_wins + 1, total_games = total_games + 1 WHERE user_id = ?', (winner_id,))
        for player_id in game['players']:
            if player_id != 0 and player_id not in winners:
                db.execute('UPDATE users SET total_games = total_games + 1 WHERE user_id = ?', (player_id,))
    else:
        winner_id = winners[0]
        winner_prize = total_pot - commission
        db.update_balance(winner_id, winner_prize)
        db.add_transaction(winner_id, "game_win", winner_prize, details=f"выигрыш в {game_type}")
        db.execute('UPDATE users SET total_wins = total_wins + 1, total_games = total_games + 1 WHERE user_id = ?', (winner_id,))
        for player_id in game['players']:
            if player_id != 0 and player_id != winner_id:
                db.execute('UPDATE users SET total_games = total_games + 1 WHERE user_id = ?', (player_id,))
    emoji_map = {"кости":"🎲","дартс":"🎯","футбол":"⚽","боулинг":"🎳","слоты":"🎰","баскетбол":"🏀"}
    game_emoji = emoji_map.get(game_type, "🎮")
    sorted_answers = sorted(answers.items(), key=lambda x: x[1], reverse=True)
    medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣", "6️⃣"]
    results_text = f"{game_emoji} <b>результаты игры</b>\n\n"
    for i, (uid, score) in enumerate(sorted_answers):
        try:
            player = await context.bot.get_chat(uid)
            name = f"@{player.username}" if player.username else player.first_name
        except:
            name = f"игрок {uid}"
        medal = medals[i] if i < len(medals) else f"{i+1}️⃣"
        if len(winners) > 1 and uid in winners:
            medal = "🏆"
        elif not len(winners) > 1 and uid == winners[0]:
            medal = "🥇"
        results_text += f"{medal} {name}: {score} {game_emoji}\n"
    results_text += f"\n💰 <b>выигрыш:</b> {(total_pot - commission):.2f}{CURRENCY}"
    if len(winners) > 1:
        results_text += f"\n👥 <b>победителей:</b> {len(winners)} (делят поровну)"
    await context.bot.send_message(game['chat_id'], results_text, parse_mode='HTML')
    for winner_id in winners:
        try:
            prize = (total_pot - commission) / len(winners) if len(winners) > 1 else (total_pot - commission)
            await context.bot.send_message(
                winner_id,
                f"🏆 <b>вы победили!</b>\n\n"
                f"🎮 <b>игра:</b> {game_type} {game_emoji}\n"
                f"💰 <b>выигрыш:</b> {prize:.2f}{CURRENCY}\n"
                f"🎯 <b>ваш результат:</b> {answers[winner_id]}",
                parse_mode='HTML'
            )
        except Exception as e:
            logger.error(f"не удалось уведомить победителя {winner_id}: {e}")
    db.finish_game(game_id, winners[0] if winners else None, total_pot - commission, commission)
    if game_id in db.active_games:
        del db.active_games[game_id]


# ==================== ТЕКСТОВЫЕ КОМАНДЫ В ЧАТЕ ====================
async def handle_chat_game_commands(update: Update, context: CallbackContext):
    user = update.effective_user
    text = update.message.text.strip().lower()
    if await quick_balance_check(update, context):
        return
    if text in ['помощь', 'help', 'команды']:
        help_text = (
            "🎮 <b>игры в чате (до 5 игроков) 👇</b>\n\n"
            f"🎲 кости [сумма] [количество игроков]\n"
            f"🎳 боулинг [сумма] [количество игроков]\n"
            f"🎯 дартс [сумма] [количество игроков]\n"
            f"⚽️ футбол [сумма] [количество игроков]\n"
            f"🏀 баскетбол [сумма] [количество игроков]\n"
            f"🎰 слоты [сумма] [количество игроков]\n\n"
            f"💡 <b>примеры:</b>\n"
            f"<code>кости 10 5</code> - игра в кости на 5 человек\n"
            f"<code>футбол 5 3</code> - футбол на 3 игрока\n\n"
            f"📋 <b>другие команды:</b>\n"
            f"<code>присоединиться abc123</code> - войти в игру\n"
            f"<code>список</code> - активные игры\n"
            f"<code>б</code> - баланс\n"
            f"<code>игры</code> - список всех игр с правилами"
        )
        await update.message.reply_text(help_text, parse_mode='HTML', reply_to_message_id=update.message.message_id)
        return
    if text in ['игры', 'games', 'список игр']:
        games_list = "\n".join([f"• {game} - {info.get('emoji', '🎮')} (игроков: {info['min_players']}-{info['max_players']})" for game, info in AVAILABLE_GAMES.items()])
        help_text = f"🎮 <b>доступные игры (до 5 игроков):</b>\n{games_list}\n\n📝 <b>как играть:</b>\n1. создать игру: <code>кости 10 2</code>\n2. другие входят: <code>присоединиться abc123</code>\n3. при заполнении бот ждёт эмодзи от игроков\n\n🎯 <b>правила:</b>\n• кости - кто больше выбросит\n• дартс - кто ближе к центру (6)\n• футбол - кто забьёт гол (1)\n• баскетбол - кто попадёт в кольцо (4-5)\n• боулинг - кто сбил больше кеглей\n• слоты - у кого лучшая комбинация\n\n💰 <b>выплаты:</b>\nпобедитель получает {int((1-COMMISSION_GAME)*100)}% от банка"
        await update.message.reply_text(help_text, parse_mode='HTML')
        return
    if text in ['профиль', 'profile', 'стата']:
        user_data = db.get_user(user.id)
        if not user_data:
            await update.message.reply_text("ℹ️ используйте /start для регистрации")
            return
        profile_text = (
            f"<b>профиль {user.first_name}</b>\n\n"
            f"🆔 <b>id:</b> <code>{user.id}</code>\n"
            f"💰 <b>баланс:</b> <i>{user_data['balance']:.2f}{CURRENCY}</i>\n"
            f"🔒 <b>в играх:</b> <i>{user_data['reserved_balance']:.2f}{CURRENCY}</i>\n\n"
            f"📊 <b>статистика:</b>\n"
            f"├ сыграно: {user_data['total_games']} игр\n"
            f"├ побед: {user_data['total_wins']}\n"
            f"├ пополнено: <i>{user_data['total_deposits']:.2f}{CURRENCY}</i>\n"
            f"└ выведено: <i>{user_data['total_withdrawals']:.2f}{CURRENCY}</i>"
        )
        await update.message.reply_text(profile_text, parse_mode='HTML')
        return
    if text in ['реф', 'рефералка', 'реферальная', 'ref']:
        user_data = db.get_user(user.id)
        if not user_data:
            await update.message.reply_text("ℹ️ используйте /start для регистрации")
            return
        ref_link = f"https://t.me/ShteckBetBot?start={user.id}"
        ref_text = (
            f"<b>партнёрская программа</b>\n\n"
            f"🔗 <b>ваша ссылка:</b>\n<code>{ref_link}</code>\n\n"
            f"🎁 <b>вы получаете:</b>\n"
            f"• {REFERRAL_BONUS}{CURRENCY} за каждого приглашенного\n"
            f"• {REFERRAL_PERCENT*100}% от каждого депозита реферала\n\n"
            f"📊 <b>ваша статистика:</b>\n"
            f"приглашено: {user_data['ref_count']} чел.\n"
            f"заработано: <i>{user_data['ref_earned']:.2f}{CURRENCY}</i>"
        )
        await update.message.reply_text(ref_text, parse_mode='HTML')
        return
    if text in ['список', 'list', 'игры список']:
        active_games = [game for game in db.active_games.values() if game.get('status') == 'waiting']
        if not active_games:
            await update.message.reply_text("📋 <b>список активных игр</b>\n\n🎮 нет активных игр в ожидании\n\n👇 создайте свою игру:\n• кости 10 2\n• дартс 5 4\n• футбол 20 2\n• боулинг 7.5 3", parse_mode='HTML')
            return
        text = "📋 <b>список активных игр</b>\n\n"
        for i, game in enumerate(active_games[:10], 1):
            emoji = AVAILABLE_GAMES.get(game['game_type'], {}).get("emoji", "🎮")
            joined = sum(1 for p in game['players'] if p != 0)
            code = game['game_id'][-6:]
            text += f"{i}. {emoji} {game['game_type']}\n   💵 <b>ставка:</b> {game['bet']:.2f}{CURRENCY}\n   👥 <b>игроков:</b> {joined}/{game['players_count']}\n   🆔 <b>код:</b> <code>{code}</code>\n   🎯 <b>ответьте:</b> <code>присоединиться {code}</code>\n\n"
        text += "💡 напишите 'кости 10 2' чтобы создать свою игру"
        await update.message.reply_text(text, parse_mode='HTML')
        return
    parts = text.split()
    if len(parts) >= 2 and parts[0] in AVAILABLE_GAMES:
        await handle_game_creation(update, context, text)
        return
    if text.startswith('присоединиться'):
        parts = text.split()
        if len(parts) < 2:
            await update.message.reply_text("❌ укажите код игры!\nпример: присоединиться abc123")
            return
        game_code = parts[1].upper()
        user_data = db.get_user(user.id)
        if not user_data:
            await update.message.reply_text("❌ сначала зарегистрируйтесь через /start")
            return
        found_game = None
        found_game_id = None
        for gid, game in db.active_games.items():
            if gid[-6:].upper() == game_code and game.get('status') == 'waiting':
                found_game = game
                found_game_id = gid
                break
        if not found_game:
            await update.message.reply_text("❌ игра не найдена или уже началась")
            return
        if user.id in found_game['players']:
            await update.message.reply_text("❌ вы уже в этой игре")
            return
        if user_data['balance'] < found_game['bet']:
            await update.message.reply_text(f"❌ недостаточно средств!\n💰 <b>требуется:</b> {found_game['bet']}{CURRENCY}\n💳 <b>баланс:</b> <i>{user_data['balance']:.2f}{CURRENCY}</i>", parse_mode='HTML')
            return
        db.update_balance(user.id, -found_game['bet'])
        db.add_transaction(user.id, "game_bet", -found_game['bet'], details=f"ставка на {found_game['game_type']}")
        db.join_game(found_game_id, user.id)
        await update_game_message_with_join(found_game_id, context, user)
        await update.message.reply_text(f"✅ вы присоединились к игре #{game_code}!")
        game = db.get_game(found_game_id)
        current_players = sum(1 for p in game['players'] if p != 0)
        if current_players == game['players_count']:
            await start_and_finish_game(found_game_id, context)


# ==================== ПЕРЕВОДЫ, ВЫВОДЫ, ПОДДЕРЖКА ====================
async def process_transfer(query, context, from_user_id: int, target_id: int, amount: float):
    user_data = db.get_user(from_user_id)
    if user_data['balance'] < amount:
        await safe_edit_message(query, f"❌ недостаточно средств! доступно: <i>{user_data['balance']:.2f}{CURRENCY}</i>", parse_mode='HTML')
        return
    target_user = db.get_user(target_id)
    if not target_user:
        await safe_edit_message(query, "❌ пользователь не найден")
        return
    db.update_balance(from_user_id, -amount)
    db.update_balance(target_id, amount)
    db.add_transaction(from_user_id, "transfer_out", -amount, details=f"перевод {target_id}")
    db.add_transaction(target_id, "transfer_in", amount, details=f"перевод от {from_user_id}")
    await safe_edit_message(query, f"✅ <b>перевод выполнен!</b>\n\n👤 <b>кому:</b> {target_id}\n💰 <b>сумма:</b> {amount:.2f}{CURRENCY}\n💳 <b>ваш новый баланс:</b> <i>{user_data['balance'] - amount:.2f}{CURRENCY}</i>", parse_mode='HTML')
    try:
        await context.bot.send_message(target_id, f"🎁 <b>вы получили перевод!</b>\n\n👤 <b>от:</b> {query.from_user.first_name} (@{query.from_user.username or 'нет'})\n💰 <b>сумма:</b> {amount:.2f}{CURRENCY}\n💳 <b>ваш новый баланс:</b> <i>{target_user['balance'] + amount:.2f}{CURRENCY}</i>", parse_mode='HTML')
    except:
        pass

async def process_withdrawal(query, context, user_id: int, amount: float):
    user_data = db.get_user(user_id)
    if user_data['balance'] < amount:
        await safe_edit_message(query, f"❌ недостаточно средств! доступно: <i>{user_data['balance']:.2f}{CURRENCY}</i>", parse_mode='HTML')
        return
    today = datetime.now().strftime('%Y-%m-%d')
    daily_withdraw = db.execute("SELECT COALESCE(SUM(amount), 0) FROM withdrawals WHERE user_id = ? AND status = 'paid' AND date(created_at) = ?", (user_id, today))[0][0] or 0
    if daily_withdraw + amount > MAX_WITHDRAW_PER_DAY:
        await safe_edit_message(query, f"❌ превышен дневной лимит вывода!\n\n💰 <b>выведено сегодня:</b> <i>{daily_withdraw:.2f}{CURRENCY}</i>\n📊 <b>лимит в день:</b> {MAX_WITHDRAW_PER_DAY}{CURRENCY}\n💸 <b>можно вывести еще:</b> <i>{MAX_WITHDRAW_PER_DAY - daily_withdraw:.2f}{CURRENCY}</i>", parse_mode='HTML')
        return
    withdrawal_id = f"wd_{user_id}_{int(time.time())}"
    db.execute('''INSERT INTO withdrawals (user_id, amount, usdt_amount, status, created_at) VALUES (?, ?, ?, ?, ?)''', (user_id, amount, amount, 'pending', datetime.now().isoformat()))
    db.update_balance(user_id, -amount)
    db.add_transaction(user_id, "withdraw", -amount, 'pending', f"вывод {withdrawal_id}")
    await safe_edit_message(query, f"<b>заявка на вывод создана</b>\n\n💰 <b>сумма:</b> {amount:.2f}{CURRENCY}\n🆔 <b>id вывода:</b> {withdrawal_id}\n⏳ обрабатывается администратором\n\n💬 ожидайте уведомления в лс", parse_mode='HTML')
    for admin_id in ADMINS:
        try:
            await context.bot.send_message(admin_id, f"🔄 <b>новая заявка на вывод</b>\n\n👤 <b>пользователь:</b> {query.from_user.first_name} (@{query.from_user.username or 'нет'})\n🆔 <b>id:</b> {user_id}\n💰 <b>сумма:</b> {amount:.2f}{CURRENCY}\n🆔 <b>id вывода:</b> {withdrawal_id}", reply_markup=get_withdrawal_keyboard(withdrawal_id), parse_mode='HTML')
        except:
            pass

async def start_support_ticket(query, context):
    clear_all_states(context)
    context.user_data['waiting_for_support'] = True
    text = f"<b>опишите вашу проблему или вопрос:</b>\n\n💬 администратор ответит вам в лс"
    await safe_edit_message(query, text, parse_mode='HTML', reply_markup=get_support_cancel_keyboard())

async def cancel_support_ticket(query, context):
    context.user_data.pop('waiting_for_support', None)
    await safe_edit_message(query, "❌ обращение отменено", reply_markup=get_back_button("back_main"))

async def check_subscription_handler(update: Update, context: CallbackContext):
    query = update.callback_query
    if not query:
        return
    await query.answer()
    user = query.from_user
    is_subscribed = False
    try:
        chat_id = CHAT_INVITE_LINK.split('/')[-1]
        member = await context.bot.get_chat_member(chat_id=chat_id, user_id=user.id)
        is_subscribed = member.status in ['member', 'administrator', 'creator']
    except:
        is_subscribed = False
    if is_subscribed or user.id in ADMINS:
        db.execute('UPDATE users SET is_subscribed = 1 WHERE user_id = ?', (user.id,))
        await safe_edit_message(query, f"✅ <b>подписка подтверждена!</b>\n\n🎮 <b>добро пожаловать в shteckbet, {user.first_name}!</b>", parse_mode='HTML')
        menu_text = "👇 <b>выберите действие:</b>"
        await context.bot.send_message(user.id, menu_text, parse_mode='HTML', reply_markup=get_main_menu())
    else:
        await safe_edit_message(query, f"❌ <b>вы еще не подписались на чат!</b>\n\n💬 <b>чат проекта:</b>\n{CHAT_INVITE_LINK}\n\n📝 вступите в чат и нажмите кнопку еще раз", reply_markup=get_verification_keyboard(), parse_mode='HTML')

async def check_payment_handler(update: Update, context: CallbackContext):
    query = update.callback_query
    if not query:
        return
    user = query.from_user
    deposits = db.execute("SELECT * FROM deposits WHERE user_id = ? AND status = 'pending' ORDER BY created_at DESC LIMIT 1", (user.id,))
    if deposits:
        deposit = deposits[0]
        invoice_id = deposit[4]
        await safe_edit_message(query, "🔄 проверяем статус платежа...")
        invoice_info = await crypto_pay.check_invoice(invoice_id)
        if invoice_info and invoice_info['status'] == 'paid':
            db.execute("UPDATE deposits SET status = 'paid', paid_at = ?, tx_hash = ? WHERE invoice_id = ?", (datetime.now().isoformat(), invoice_info.get('hash', ''), invoice_id))
            db.update_balance(user.id, deposit[2])
            db.add_transaction(user.id, "deposit", deposit[2], "completed", f"инвойс {invoice_id}")
            user_data = db.get_user(user.id)
            await safe_edit_message(query, f"✅ <b>платеж подтвержден!</b>\n\n💰 <b>сумма:</b> <i>{deposit[2]:.2f}{CURRENCY}</i>\n💳 <b>новый баланс:</b> <i>{user_data['balance']:.2f}{CURRENCY}</i>\n🆔 <b>транзакция:</b> {invoice_id[:8]}...", parse_mode='HTML')
        else:
            await safe_edit_message(query, f"⏳ <b>платеж еще не получен</b>\n\nстатус: {invoice_info['status'] if invoice_info else 'неизвестно'}\n💰 сумма: {deposit[2]:.2f}{CURRENCY}\n\nпопробуйте проверить через минуту", parse_mode='HTML')
    else:
        await safe_edit_message(query, "❌ не найдено ожидающих платежей")


# ==================== АДМИН ПАНЕЛЬ ====================
async def admin_handler(update: Update, context: CallbackContext):
    user = update.effective_user
    if user.id not in ADMINS:
        await update.message.reply_text("❌ у вас нет прав для этой команды")
        return
    users_count = db.execute("SELECT COUNT(*) FROM users")[0][0]
    active_users = db.execute("SELECT COUNT(*) FROM users WHERE last_active > datetime('now', '-1 day')")[0][0]
    total_balance = db.execute("SELECT SUM(balance) FROM users")[0][0] or 0
    total_games = db.execute("SELECT SUM(total_games) FROM users")[0][0] or 0
    active_games_count = len(db.active_games)
    text = (
        f"👑 <b>админ панель shteckbet</b>\n\n"
        f"📊 <b>статистика:</b>\n"
        f"├ пользователей: {users_count}\n"
        f"├ активных (24ч): {active_users}\n"
        f"├ общий баланс: <i>{total_balance:.2f}{CURRENCY}</i>\n"
        f"├ сыграно игр: {total_games}\n"
        f"└ активных игр: {active_games_count}\n\n"
        f"💰 <b>финансы:</b>\n"
        f"├ комиссия с игр: {COMMISSION_GAME*100}%\n"
        f"└ комиссия с аукционов: {COMMISSION_AUCTION*100}%\n\n"
        f"⚙️ <b>управление:</b>"
    )
    await update.message.reply_text(text, parse_mode='HTML', reply_markup=get_admin_menu())

async def admin_stats(query, context):
    await query.answer()
    today = datetime.now().strftime('%Y-%m-%d')
    deposits_today = db.execute("SELECT COALESCE(SUM(amount), 0) FROM deposits WHERE status = 'paid' AND date(created_at) = ?", (today,))[0][0] or 0
    withdrawals_today = db.execute("SELECT COALESCE(SUM(amount), 0) FROM withdrawals WHERE status = 'paid' AND date(created_at) = ?", (today,))[0][0] or 0
    games_today = db.execute("SELECT COUNT(*) FROM games WHERE date(created_at) = ?", (today,))[0][0]
    auctions_today = db.execute("SELECT COUNT(*) FROM auctions WHERE date(created_at) = ?", (today,))[0][0]
    text = f"📈 <b>подробная статистика</b>\n\n📅 <b>за сегодня ({today}):</b>\n├ пополнений: <i>{deposits_today:.2f}{CURRENCY}</i>\n├ выводов: <i>{withdrawals_today:.2f}{CURRENCY}</i>\n├ создано игр: {games_today}\n└ создано аукционов: {auctions_today}\n\n💎 <b>наши доходы:</b>\n├ с игр: {COMMISSION_GAME*100}% от каждого банка\n└ с аукционов: {COMMISSION_AUCTION*100}% от каждого банка"
    await safe_edit_message(query, text, parse_mode='HTML')

async def admin_create_promo(query, context):
    await query.answer()
    clear_all_states(context)
    context.user_data['admin_creating_promo'] = True
    await safe_edit_message(query, "<b>создание промокода</b>\n\n📝 <b>введите данные в формате:</b>\nсумма количество_активаций\n\nпример: <code>5 10</code>\n(создает промокод на 5$ с 10 активациями)", parse_mode='HTML')

async def admin_start_auction(query, context):
    await query.answer()
    clear_all_states(context)
    context.user_data['admin_creating_auction'] = True
    await safe_edit_message(query, "<b>создание аукциона</b>\n\n📝 <b>введите данные в формате:</b>\nцена название_лота\n\nпример: <code>50 iphone 15 pro</code>\n(стартовая цена: 50$, лот: iphone 15 pro)", parse_mode='HTML')

async def admin_withdrawals(query, context):
    await query.answer()
    withdrawals = db.execute("SELECT * FROM withdrawals WHERE status = 'pending' ORDER BY created_at DESC LIMIT 10")
    if not withdrawals:
        await safe_edit_message(query, "✅ нет заявок на вывод")
        return
    text = "💰 <b>заявки на вывод</b>\n\n"
    keyboard = []
    for wd in withdrawals:
        user = db.get_user(wd[1])
        username = user['username'] if user and user['username'] else "нет username"
        text += f"🆔 <b>id:</b> {wd[0]}\n👤 <b>пользователь:</b> {user['first_name']} (@{username})\n💰 <b>сумма:</b> {wd[2]:.2f}{CURRENCY}\n⏰ <b>время:</b> {datetime.fromisoformat(wd[7]).strftime('%H:%M')}\n{'-'*20}\n"
        keyboard.append([InlineKeyboardButton(f"✅ {wd[0]} - {wd[2]:.2f}{CURRENCY}", callback_data=f"approve_wd_{wd[0]}"), InlineKeyboardButton(f"❌ отклонить", callback_data=f"reject_wd_{wd[0]}")])
    keyboard.append([InlineKeyboardButton("назад", callback_data="back_main")])
    await safe_edit_message(query, text, reply_markup=InlineKeyboardMarkup(keyboard))

async def admin_support(query, context):
    await query.answer()
    tickets = db.execute("SELECT * FROM support_tickets WHERE status = 'open' ORDER BY created_at DESC LIMIT 10")
    if not tickets:
        text = "✅ нет открытых обращений"
    else:
        text = "📩 <b>открытые обращения</b>\n\n"
        for ticket in tickets:
            user_data = db.get_user(ticket[1])
            username = user_data['username'] if user_data and user_data['username'] else "нет username"
            text += f"🆔 <b>id:</b> {ticket[0]}\n👤 <b>от:</b> {user_data['first_name']} (@{username})\n💬 <b>сообщение:</b> {ticket[2][:50]}...\n⏰ <b>время:</b> {datetime.fromisoformat(ticket[6]).strftime('%H:%M')}\n{'-'*20}\n"
    await safe_edit_message(query, text, parse_mode='HTML')

async def admin_broadcast(query, context):
    await query.answer()
    clear_all_states(context)
    context.user_data['admin_broadcasting'] = True
    await safe_edit_message(query, "<b>рассылка сообщений</b>\n\n📝 <b>введите сообщение для рассылки всем пользователям:</b>", parse_mode='HTML')

async def admin_check_payments(query, context):
    await query.answer()
    await safe_edit_message(query, "🔄 проверяю все ожидающие платежи...")
    await check_pending_deposits(context)
    pending = db.execute("SELECT COUNT(*) FROM deposits WHERE status = 'pending'")[0][0]
    paid = db.execute("SELECT COUNT(*) FROM deposits WHERE status = 'paid'")[0][0]
    total = db.execute("SELECT SUM(amount) FROM deposits WHERE status = 'paid'")[0][0] or 0
    await safe_edit_message(query, f"✅ <b>проверка завершена</b>\n\n📊 <b>статистика депозитов:</b>\n├ ожидают: {pending}\n├ оплачено: {paid}\n└ общая сумма: <i>{total:.2f}{CURRENCY}</i>", parse_mode='HTML')

async def approve_withdrawal(query, context, withdrawal_id: str, admin_id: int):
    result = db.execute("SELECT * FROM withdrawals WHERE id = ? AND status = 'pending'", (withdrawal_id,))
    if not result:
        await query.answer("❌ заявка не найдена", show_alert=True)
        return
    withdrawal = result[0]
    user_id = withdrawal[1]
    amount = withdrawal[2]
    withdrawal_result = await crypto_pay.create_withdrawal(amount, user_id)
    if not withdrawal_result:
        await query.answer("❌ ошибка при создании вывода", show_alert=True)
        return
    db.execute('''UPDATE withdrawals SET status = 'paid', admin_id = ?, admin_comment = 'выполнено', updated_at = ? WHERE id = ?''', (admin_id, datetime.now().isoformat(), withdrawal_id))
    db.add_transaction(user_id, "withdraw", -amount, 'completed', f"вывод подтвержден {admin_id}")
    await safe_edit_message(query, f"✅ <b>вывод подтвержден и оплачен</b>\n\n💰 <b>сумма:</b> {amount:.2f}{CURRENCY}\n🆔 <b>id вывода:</b> {withdrawal_id}\n👤 <b>подтвердил:</b> {admin_id}", parse_mode='HTML')
    try:
        await context.bot.send_message(user_id, f"✅ <b>ваш вывод выполнен!</b>\n\n💰 <b>сумма:</b> {amount:.2f}{CURRENCY}\n🆔 <b>id операции:</b> {withdrawal_id}\n⏰ <b>время:</b> {datetime.now().strftime('%H:%M:%S')}\n\n💎 средства отправлены на ваш кошелек", parse_mode='HTML')
    except:
        pass

async def reject_withdrawal(query, context, withdrawal_id: str, admin_id: int):
    result = db.execute("SELECT * FROM withdrawals WHERE id = ? AND status = 'pending'", (withdrawal_id,))
    if not result:
        await query.answer("❌ заявка не найдена", show_alert=True)
        return
    withdrawal = result[0]
    user_id = withdrawal[1]
    amount = withdrawal[2]
    db.update_balance(user_id, amount)
    db.execute('''UPDATE withdrawals SET status = 'rejected', admin_id = ?, admin_comment = 'отклонено администратором', updated_at = ? WHERE id = ?''', (admin_id, datetime.now().isoformat(), withdrawal_id))
    db.add_transaction(user_id, "withdraw_refund", amount, details=f"возврат отклоненного вывода {withdrawal_id}")
    await safe_edit_message(query, f"❌ <b>вывод отклонен</b>\n\n💰 <b>сумма:</b> {amount:.0f}{CURRENCY} возвращена пользователю\n🆔 <b>id вывода:</b> {withdrawal_id}", parse_mode='HTML')
    try:
        await context.bot.send_message(user_id, f"❌ <b>ваша заявка на вывод отклонена</b>\n\n💰 <b>сумма:</b> {amount:.2f}{CURRENCY} возвращена на ваш баланс\n💬 <b>причина:</b> отклонено администратором\n\n📞 по вопросам обращайтесь в поддержку", parse_mode='HTML')
    except:
        pass

async def create_auction_command(update: Update, context: CallbackContext):
    user = update.effective_user
    if user.id not in ADMINS:
        await update.message.reply_text("❌ только для администраторов")
        return
    if len(context.args) < 2:
        await update.message.reply_text("❌ формат: /auction [цена] [название лота]\nпример: /auction 50 iphone 15 pro")
        return
    try:
        start_price = float(context.args[0])
        item_name = " ".join(context.args[1:])
        if start_price < MIN_BET:
            await update.message.reply_text(f"❌ минимальная цена: {MIN_BET}{CURRENCY}")
            return
        auction_id = f"auc_{int(time.time())}"
        end_time = datetime.now() + timedelta(hours=AUCTION_DURATION_HOURS)
        db.execute('''INSERT INTO auctions (auction_id, item_name, start_price, current_price, end_time, created_by, created_at, status, bid_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''', (auction_id, item_name, start_price, start_price, end_time.isoformat(), user.id, datetime.now().isoformat(), 'active', 0))
        auction_data = {'auction_id': auction_id, 'item_name': item_name, 'start_price': start_price, 'current_price': start_price, 'current_bidder_id': None, 'current_bidder_name': None, 'current_bidder_username': None, 'bid_count': 0, 'end_time': end_time.isoformat(), 'status': 'active', 'created_by': user.id, 'created_at': datetime.now().isoformat(), 'last_bid_at': None, 'channel_message_id': None, 'winner_id': None, 'winner_prize': 0.0, 'commission': 0.0}
        db.active_auctions[auction_id] = auction_data
        await update.message.reply_text(f"✅ <b>аукцион создан!</b>\n🎰 <b>лот:</b> {item_name}\n💰 <b>цена:</b> {start_price:.0f}{CURRENCY}\n🆔 <b>id:</b> {auction_id[-8:]}\n⏳ <b>завершится:</b> {end_time.strftime('%d.%m.%Y %H:%M')}", parse_mode='HTML')
        await send_auction_to_channel(context, auction_id)
    except ValueError:
        await update.message.reply_text("❌ неверная сумма!")


# ==================== ВЕБХУК ДЛЯ ПРОВЕРКИ ДЕПОЗИТОВ ====================
async def check_pending_deposits(context: CallbackContext):
    try:
        deposits = db.execute("SELECT * FROM deposits WHERE status = 'pending' AND created_at > datetime('now', '-2 hours')")
        for deposit in deposits:
            deposit_id, user_id, amount, usdt_amount, invoice_id, status, created_at, paid_at, tx_hash = deposit
            invoice_info = await crypto_pay.check_invoice(invoice_id)
            if invoice_info and invoice_info['status'] == 'paid':
                db.execute("UPDATE deposits SET status = 'paid', paid_at = ?, tx_hash = ? WHERE invoice_id = ?", (datetime.now().isoformat(), invoice_info.get('hash', ''), invoice_id))
                user = db.get_user(user_id)
                if user:
                    db.update_balance(user_id, amount)
                    db.add_transaction(user_id, "deposit", amount, "completed", f"инвойс {invoice_id}")
                    try:
                        await context.bot.send_message(user_id, f"✅ пополнение успешно!\n\n💰 сумма: {amount:.2f}{CURRENCY}\n💳 новый баланс: <i>{user['balance'] + amount:.2f}{CURRENCY}</i>\n🆔 транзакция: {invoice_id[:8]}...", parse_mode='HTML')
                    except:
                        pass
                    if user['ref_by']:
                        ref_bonus = amount * REFERRAL_PERCENT
                        db.update_balance(user['ref_by'], ref_bonus)
                        db.execute('UPDATE users SET ref_earned = ref_earned + ? WHERE user_id = ?', (ref_bonus, user['ref_by']))
                        db.add_transaction(user['ref_by'], "ref_bonus", ref_bonus, details=f"реферальный бонус от депозита {user_id}")
                        logger.info(f"referral bonus {ref_bonus} paid to {user['ref_by']}")
                logger.info(f"deposit {invoice_id} paid for user {user_id}")
    except Exception as e:
        logger.error(f"error checking deposits: {e}")


# ==================== УНИВЕРСАЛЬНЫЙ ОБРАБОТЧИК ====================
async def universal_handler(update: Update, context: CallbackContext):
    user = update.effective_user
    text = update.message.text if update.message else ""
    chat_type = update.effective_chat.type
    
    if chat_type in ['group', 'supergroup']:
        if text and not text.startswith('/'):
            text_lower = text.lower().strip()
            parts = text_lower.split()
            if (parts and parts[0] in AVAILABLE_GAMES or 
                text_lower.startswith('присоединиться') or
                text_lower in ['помощь', 'help', 'команды', 'игры', 'games', 'список игр',
                             'профиль', 'profile', 'стата', 'реф', 'рефералка', 
                             'реферальная', 'ref', 'список', 'list', 'игры список',
                             'б', 'баланс', 'balance', 'b']):
                await handle_chat_game_commands(update, context)
                return
            else:
                return
        elif text and text.startswith('/'):
            if text.startswith('/start'):
                await start_handler(update, context)
            elif text.startswith('/balance'):
                await quick_balance_check(update, context)
            elif text.startswith('/admin'):
                await admin_handler(update, context)
            elif text.startswith('/auction'):
                await create_auction_command(update, context)
            else:
                return
        return
    
    if await quick_balance_check(update, context):
        return
    
    if 'awaiting' in str(context.user_data) or 'waiting_for_support' in context.user_data or context.user_data.get('awaiting_auction_bid'):
        await handle_message_input(update, context)
        return
    
    if text and not text.startswith('/'):
        text_lower = text.lower().strip()
        parts = text_lower.split()
        if (parts and parts[0] in AVAILABLE_GAMES or 
            text_lower.startswith('присоединиться') or
            text_lower in ['помощь', 'help', 'команды', 'игры', 'games', 'список игр',
                         'профиль', 'profile', 'стата', 'реф', 'рефералка', 
                         'реферальная', 'ref', 'список', 'list', 'игры список',
                         'б', 'баланс', 'balance', 'b']):
            await handle_chat_game_commands(update, context)
            return
    
    if text.startswith('/admin'):
        await admin_handler(update, context)
        return
    
    user_data = db.get_user(user.id)
    if user_data:
        welcome_text = f"🎮 <b>добро пожаловать в shteckbet, {user.first_name}!</b>"
        await update.message.reply_text(welcome_text, parse_mode='HTML')
        menu_text = "👇 <b>выберите действие:</b>"
        await update.message.reply_text(menu_text, parse_mode='HTML', reply_markup=get_main_menu())

async def handle_message_input(update: Update, context: CallbackContext):
    user = update.effective_user
    text = update.message.text.strip()
    logger.info(f"пользователь {user.id} ввел: '{text}'. состояния: {dict(context.user_data)}")
    
    if update.effective_chat.type in ['group', 'supergroup']:
        return
    
    # сначала проверяем, не кидает ли игрок эмодзи в активной игре
    active_game = None
    for gid, game in db.active_games.items():
        if game.get('status') == 'waiting_answers':
            if user.id in game.get('players', []):
                active_game = game
                break
    if active_game:
        await handle_game_emoji(update, context)
        return
    
    # ставка на аукцион
    if 'awaiting_auction_bid' in context.user_data:
        auction_id = context.user_data['awaiting_auction_bid']
        try:
            bid_amount = float(text)
            auction = db.get_auction(auction_id)
            if not auction or auction['status'] != 'active':
                await update.message.reply_text("❌ аукцион не активен")
                context.user_data.pop('awaiting_auction_bid', None)
                return
            try:
                end_time = datetime.fromisoformat(auction['end_time'])
                if datetime.now() > end_time:
                    await update.message.reply_text("❌ время аукциона истекло")
                    context.user_data.pop('awaiting_auction_bid', None)
                    return
            except:
                await update.message.reply_text("❌ ошибка проверки аукциона")
                return
            min_bid = auction['current_price'] + MIN_AUCTION_STEP
            if bid_amount < min_bid:
                await update.message.reply_text(f"❌ минимальная ставка: {min_bid:.0f}$\nтекущая цена: {auction['current_price']:.0f}$\nминимальный шаг: {MIN_AUCTION_STEP}$")
                return
            user_data = db.get_user(user.id)
            if not user_data or user_data['balance'] < bid_amount:
                await update.message.reply_text(f"❌ недостаточно средств! нужно: {bid_amount:.0f}$")
                return
            await update.message.reply_text(
                f"<b>подтверждение ставки</b>\n\n"
                f"📦 <b>лот:</b> {auction['item_name']}\n"
                f"💰 <b>ваша ставка:</b> {bid_amount:.0f}$\n"
                f"💵 <b>текущая цена:</b> {auction['current_price']:.0f}$\n"
                f"📈 <b>повышение на:</b> {bid_amount - auction['current_price']:.0f}$\n\n"
                f"✅ для подтверждения нажмите кнопку ниже:",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("✅ подтвердить ставку", callback_data=f"confirm_bid_{auction_id}_{bid_amount}")],
                    [InlineKeyboardButton("❌ отменить", callback_data=f"cancel_bid_{auction_id}")]
                ]),
                parse_mode='HTML'
            )
            context.user_data.pop('awaiting_auction_bid', None)
        except ValueError:
            await update.message.reply_text("❌ введите число!")
        return
    
    if context.user_data.get('awaiting_deposit'):
        try:
            amount = float(text)
            if amount < MIN_DEPOSIT:
                await update.message.reply_text(f"❌ минимум: {MIN_DEPOSIT}{CURRENCY}")
                return
            today = datetime.now().strftime('%Y-%m-%d')
            user_data = db.get_user(user.id)
            daily_used = user_data['daily_deposit'] if user_data['last_deposit_date'] == today else 0
            if daily_used + amount > MAX_DEPOSIT_PER_DAY:
                await update.message.reply_text(f"❌ превышен дневной лимит!\n\n💰 <b>использовано сегодня:</b> <i>{daily_used:.2f}{CURRENCY}</i>\n📊 <b>лимит в день:</b> {MAX_DEPOSIT_PER_DAY}{CURRENCY}\n💸 <b>можно пополнить еще:</b> <i>{MAX_DEPOSIT_PER_DAY - daily_used:.2f}{CURRENCY}</i>", parse_mode='HTML')
                return
            invoice = await crypto_pay.create_invoice(amount, user.id)
            if not invoice:
                await update.message.reply_text("❌ ошибка создания платежа\n\nпожалуйста, попробуйте позже или обратитесь в поддержку", parse_mode='HTML')
                return
            db.execute('''INSERT INTO deposits (user_id, amount, usdt_amount, invoice_id, status, created_at) VALUES (?, ?, ?, ?, ?, ?)''', (user.id, amount, amount, invoice['invoice_id'], 'pending', datetime.now().isoformat()))
            deposit_text = f"<b>счет на оплату создан</b>\n\n💰 <b>сумма:</b> <i>{amount:.2f}{CURRENCY}</i>\n🆔 <b>id транзакции:</b> <code>{invoice['invoice_id']}</code>\n⏳ счет действителен 1 час\n\n👇 нажмите кнопку для оплаты через @cryptobot"
            await update.message.reply_text(deposit_text, parse_mode='HTML', reply_markup=get_payment_keyboard(invoice['pay_url']))
            instruction = f"<b>инструкция по оплате:</b>\n\n1. нажмите кнопку 'оплатить в cryptobot'\n2. в открывшемся @cryptobot нажмите 'оплатить'\n3. выберите криптовалюту (usdt, btc, eth и др.)\n4. подтвердите платеж\n5. баланс зачислится автоматически в течение 1-2 минут\n\n🔄 если платеж не зачислился, нажмите 'проверить оплату'"
            await update.message.reply_text(instruction, parse_mode='HTML')
            context.user_data.pop('awaiting_deposit', None)
        except ValueError:
            await update.message.reply_text("❌ введите число!")
    
    elif context.user_data.get('awaiting_withdraw'):
        try:
            amount = float(text)
            if amount < MIN_WITHDRAW:
                await update.message.reply_text(f"❌ минимум: {MIN_WITHDRAW}{CURRENCY}")
                return
            user_data = db.get_user(user.id)
            if user_data['balance'] < amount:
                await update.message.reply_text(f"❌ недостаточно средств! доступно: <i>{user_data['balance']:.2f}{CURRENCY}</i>", parse_mode='HTML')
                return
            today = datetime.now().strftime('%Y-%m-%d')
            daily_withdraw = db.execute("SELECT COALESCE(SUM(amount), 0) FROM withdrawals WHERE user_id = ? AND status = 'paid' AND date(created_at) = ?", (user.id, today))[0][0] or 0
            if daily_withdraw + amount > MAX_WITHDRAW_PER_DAY:
                await update.message.reply_text(f"❌ превышен дневной лимит вывода!\n\n💰 <b>выведено сегодня:</b> <i>{daily_withdraw:.2f}{CURRENCY}</i>\n📊 <b>лимит в день:</b> {MAX_WITHDRAW_PER_DAY}{CURRENCY}\n💸 <b>можно вывести еще:</b> <i>{MAX_WITHDRAW_PER_DAY - daily_withdraw:.2f}{CURRENCY}</i>", parse_mode='HTML')
                return
            await update.message.reply_text(f"<b>подтверждение вывода</b>\n\n💰 <b>сумма:</b> {amount:.2f}{CURRENCY}\n💳 <b>ваш баланс:</b> <i>{user_data['balance']:.2f}{CURRENCY}</i>\n\n✅ подтвердите вывод:", reply_markup=get_withdraw_confirm_keyboard(amount), parse_mode='HTML')
            context.user_data.pop('awaiting_withdraw', None)
        except ValueError:
            await update.message.reply_text("❌ введите число!")
    
    elif context.user_data.get('awaiting_transfer'):
        try:
            parts = text.split()
            if len(parts) != 2:
                await update.message.reply_text("❌ формат: id сумма\nпример: 123456789 10")
                return
            target_id = int(parts[0])
            amount = float(parts[1])
            if amount < 1:
                await update.message.reply_text(f"❌ минимум: 1{CURRENCY}")
                return
            user_data = db.get_user(user.id)
            if user_data['balance'] < amount:
                await update.message.reply_text(f"❌ недостаточно средств! доступно: <i>{user_data['balance']:.2f}{CURRENCY}</i>", parse_mode='HTML')
                return
            target_user = db.get_user(target_id)
            if not target_user:
                await update.message.reply_text("❌ пользователь не найден")
                return
            await update.message.reply_text(f"<b>подтверждение перевода</b>\n\n👤 <b>кому:</b> id {target_id}\n💰 <b>сумма:</b> {amount:.2f}{CURRENCY}\n💳 <b>ваш баланс:</b> <i>{user_data['balance']:.2f}{CURRENCY}</i>\n\n✅ подтвердите перевод:", reply_markup=get_transfer_confirm_keyboard(target_id, amount), parse_mode='HTML')
            context.user_data.pop('awaiting_transfer', None)
        except ValueError:
            await update.message.reply_text("❌ неверный формат!")
    
    elif context.user_data.get('awaiting_promocode'):
        code = text.upper().strip()
        result = db.execute("SELECT * FROM promocodes WHERE code = ? AND activations_left > 0 AND expires_at > ? AND is_active = 1", (code, datetime.now().isoformat()))
        if not result:
            await update.message.reply_text("❌ промокод не найден или истек")
            return
        activated = db.execute("SELECT COUNT(*) FROM promocode_activations WHERE user_id = ? AND code = ?", (user.id, code))[0][0]
        if activated > 0:
            await update.message.reply_text("❌ вы уже активировали этот промокод")
            return
        db.execute("UPDATE promocodes SET activations_left = activations_left - 1 WHERE code = ?", (code,))
        db.execute("INSERT INTO promocode_activations (user_id, code, activated_at) VALUES (?, ?, ?)", (user.id, code, datetime.now().isoformat()))
        amount = result[0][1]
        db.update_balance(user.id, amount)
        db.add_transaction(user.id, "promocode", amount, details=f"промокод {code}")
        user_data = db.get_user(user.id)
        await update.message.reply_text(f"✅ <b>промокод активирован!</b>\n\n🎫 <b>код:</b> {code}\n💰 <b>сумма:</b> {amount:.2f}{CURRENCY}\n💳 <b>ваш баланс:</b> <i>{user_data['balance']:.2f}{CURRENCY}</i>", parse_mode='HTML')
        context.user_data.pop('awaiting_promocode', None)
    
    elif context.user_data.get('waiting_for_support'):
        db.execute('''INSERT INTO support_tickets (user_id, user_message, status, created_at) VALUES (?, ?, ?, ?)''', (user.id, text, 'open', datetime.now().isoformat()))
        await update.message.reply_text(f"✅ <b>сообщение отправлено!</b>\n\n📩 ваше обращение передано администратору\n⏳ ожидайте ответа в лс", parse_mode='HTML')
        for admin_id in ADMINS:
            try:
                await context.bot.send_message(admin_id, f"📩 <b>новое обращение в техподдержку</b>\n\n👤 <b>от:</b> {user.first_name} (@{user.username or 'нет'})\n🆔 <b>id:</b> {user.id}\n💬 <b>сообщение:</b>\n{text}", parse_mode='HTML')
            except:
                pass
        context.user_data.pop('waiting_for_support', None)
    
    elif context.user_data.get('admin_creating_promo') and user.id in ADMINS:
        try:
            parts = text.split()
            if len(parts) != 2:
                await update.message.reply_text("❌ формат: сумма количество\nпример: 5 10")
                return
            amount = float(parts[0])
            activations = int(parts[1])
            if amount <= 0 or activations <= 0:
                await update.message.reply_text("❌ сумма и количество должны быть больше 0")
                return
            code = ''.join(random.choices('ABCDEFGHJKLMNPQRSTUVWXYZ23456789', k=8))
            expires = datetime.now() + timedelta(days=30)
            db.execute('''INSERT INTO promocodes (code, amount, activations_total, activations_left, created_by, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?)''', (code, amount, activations, activations, user.id, datetime.now().isoformat(), expires.isoformat()))
            await update.message.reply_text(f"✅ <b>промокод создан!</b>\n\n🎫 <b>код:</b> {code}\n💰 <b>сумма:</b> {amount:.2f}{CURRENCY}\n🔢 <b>активаций:</b> {activations}\n⏳ действует 30 дней", parse_mode='HTML')
            context.user_data.pop('admin_creating_promo', None)
        except ValueError:
            await update.message.reply_text("❌ неверные параметры")
    
    elif context.user_data.get('admin_creating_auction') and user.id in ADMINS:
        try:
            parts = text.split()
            if len(parts) < 2:
                await update.message.reply_text("❌ формат: цена название\nпример: 50 iphone 15 pro")
                return
            start_price = float(parts[0])
            item_name = " ".join(parts[1:])
            if start_price < MIN_BET:
                await update.message.reply_text(f"❌ минимальная цена: {MIN_BET}{CURRENCY}")
                return
            auction_id = f"auc_{user.id}_{int(time.time())}"
            end_time = datetime.now() + timedelta(hours=AUCTION_DURATION_HOURS)
            db.execute('''INSERT INTO auctions (auction_id, item_name, start_price, current_price, end_time, created_by, created_at, status, bid_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''', (auction_id, item_name, start_price, start_price, end_time.isoformat(), user.id, datetime.now().isoformat(), 'active', 0))
            auction_data = {'auction_id': auction_id, 'item_name': item_name, 'start_price': start_price, 'current_price': start_price, 'current_bidder_id': None, 'current_bidder_name': None, 'current_bidder_username': None, 'bid_count': 0, 'end_time': end_time.isoformat(), 'status': 'active', 'created_by': user.id, 'created_at': datetime.now().isoformat(), 'last_bid_at': None, 'channel_message_id': None, 'winner_id': None, 'winner_prize': 0.0, 'commission': 0.0}
            db.active_auctions[auction_id] = auction_data
            await update.message.reply_text(f"✅ <b>аукцион создан!</b>\n\n🎰 <b>лот:</b> {item_name}\n💰 <b>стартовая цена:</b> {start_price:.0f}{CURRENCY}\n🆔 <b>id аукциона:</b> {auction_id[-8:]}\n⏳ <b>завершится:</b> {end_time.strftime('%d.%m.%Y %H:%M')}", parse_mode='HTML')
            await send_auction_to_channel(context, auction_id)
            context.user_data.pop('admin_creating_auction', None)
        except ValueError:
            await update.message.reply_text("❌ неверная цена")
    
    elif context.user_data.get('admin_broadcasting') and user.id in ADMINS:
        users = db.execute("SELECT user_id FROM users WHERE is_banned = 0")
        sent = 0
        failed = 0
        await update.message.reply_text(f"🔄 начинаю рассылку для {len(users)} пользователей...")
        for user_row in users:
            try:
                await context.bot.send_message(user_row[0], f"📢 <b>объявление от администрации</b>\n\n{text}", parse_mode='HTML')
                sent += 1
                await asyncio.sleep(0.05)
            except:
                failed += 1
        await update.message.reply_text(f"✅ <b>рассылка завершена!</b>\n\n📤 <b>отправлено:</b> {sent}\n❌ <b>не отправлено:</b> {failed}", parse_mode='HTML')
        context.user_data.pop('admin_broadcasting', None)


# ==================== ОШИБКИ ====================
async def error_handler(update: Update, context: CallbackContext):
    try:
        raise context.error
    except Exception as e:
        logger.error(f"произошла ошибка: {e}", exc_info=True)
        if update and update.effective_user:
            try:
                await context.bot.send_message(update.effective_user.id, "❌ произошла ошибка. пожалуйста, попробуйте позже или обратитесь в поддержку.")
            except:
                pass


# ==================== ЗАПУСК БОТА ====================
async def load_active_auctions_on_startup():
    try:
        result = db.execute("SELECT * FROM auctions WHERE status = 'active'")
        logger.info(f"найдено {len(result)} активных аукционов в бд")
        if result:
            columns = ['auction_id', 'item_name', 'start_price', 'current_price',
                      'current_bidder_id', 'current_bidder_name', 'current_bidder_username',
                      'bid_count', 'end_time', 'status', 'created_by', 'created_at',
                      'last_bid_at', 'channel_message_id', 'winner_id', 'winner_prize', 'commission']
            for row in result:
                auction_data = dict(zip(columns, row))
                db.active_auctions[auction_data['auction_id']] = auction_data
                logger.info(f"загружен активный аукцион: {auction_data['auction_id']}")
    except Exception as e:
        logger.error(f"ошибка загрузки активных аукционов: {e}")

async def check_auctions_periodically():
    while True:
        try:
            for auction_id in list(db.active_auctions.keys()):
                auction = db.active_auctions.get(auction_id)
                if auction:
                    try:
                        end_time = datetime.fromisoformat(auction['end_time'])
                        if datetime.now() > end_time:
                            logger.info(f"аукцион {auction_id} просрочен, завершаем...")
                            db.execute("UPDATE auctions SET status = 'finished' WHERE auction_id = ?", (auction_id,))
                            del db.active_auctions[auction_id]
                    except:
                        del db.active_auctions[auction_id]
        except Exception as e:
            logger.error(f"ошибка в периодической проверке аукционов: {e}")
        await asyncio.sleep(30)

async def main_async():
    application = Application.builder().token(BOT_TOKEN).build()
    await load_active_auctions_on_startup()
    application.add_error_handler(error_handler)
    application.add_handler(CallbackQueryHandler(callback_handler))
    application.add_handler(CommandHandler("start", start_handler))
    application.add_handler(CommandHandler("admin", admin_handler))
    application.add_handler(CommandHandler("auction", create_auction_command))
    application.add_handler(CommandHandler("balance", lambda u,c: quick_balance_check(u,c)))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, universal_handler))
    asyncio.create_task(check_auctions_periodically())
    logger.info("🚀 shteckbet bot запущен!")
    try:
        await application.initialize()
        await application.start()
        await application.updater.start_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True, poll_interval=0.5, timeout=30)
        await asyncio.Event().wait()
    except asyncio.CancelledError:
        logger.info("бот получил сигнал остановки")
    except Exception as e:
        logger.error(f"ошибка запуска бота: {e}")
    finally:
        await crypto_pay.close()
        await application.stop()
        logger.info("бот остановлен")

def main():
    try:
        asyncio.run(main_async())
    except KeyboardInterrupt:
        logger.info("бот остановлен пользователем")
    except Exception as e:
        logger.error(f"ошибка: {e}")

if __name__ == "__main__":
    main()