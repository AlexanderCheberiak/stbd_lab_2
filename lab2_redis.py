import redis
import json
import time
import mysql.connector

# --- КОНФІГУРАЦІЯ ---
REDIS_HOST = 'localhost'
REDIS_PORT = 6379
REDIS_DB = 0

MYSQL_CONFIG = {
    'user': 'admin',
    'password': 'qwerty1234',
    'host': 'localhost',
    'database': 'RealEstateDB'
}

def real_estate_caching_demo():
    print("\n--- СЦЕНАРІЙ: КЕШУВАННЯ ПОШУКУ НЕРУХОМОСТІ ---")
    
    r = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, db=REDIS_DB, decode_responses=True)
    
    # Очистимо кеш 
    r.delete('cache:properties:all')

    def get_properties_smart(force_refresh=False):
        cache_key = 'cache:properties:all'
        
        start_time = time.time()
        cached_data = r.get(cache_key)
        
        if cached_data and not force_refresh:
            data = json.loads(cached_data)
            duration = time.time() - start_time
            print(f"Отримано {len(data)} записів з Redis за {duration:.4f} сек")
            return data
        
        # Даних немає, йдемо в MySQL
        print("Йдемо в MySQL...")
        mysql_conn = mysql.connector.connect(**MYSQL_CONFIG)
        cursor = mysql_conn.cursor(dictionary=True)
        
        # Важкий запит 
        cursor.execute("SELECT id, title, address_id FROM Properties LIMIT 5000")
        data = cursor.fetchall()
        
        mysql_conn.close()
        
        # КРОК 3: Зберігаємо в Redis на 60 секунд
        # Redis зберігає рядки, тому перетворюємо список у JSON
        r.set(cache_key, json.dumps(data), ex=60)
        
        duration = time.time() - start_time
        print(f"💾 Завантажено з DB і збережено в кеш за {duration:.4f} сек")
        return data

    # Симуляція користувачів
    
    print("1. Перший користувач заходить на сайт (кеш пустий):")
    get_properties_smart()
    
    print("\n2. Другий користувач заходить на ту ж сторінку:")
    get_properties_smart()
    
    print("\n3. Третій користувач оновлює сторінку:")
    get_properties_smart()

if __name__ == "__main__":
    try:
        real_estate_caching_demo()
    except Exception as e:
        print(f"Помилка: {e}")
        print("Переконайтеся, що сервер Redis запущено!")