import time
import json
import random
import mysql.connector
from pymongo import MongoClient
from faker import Faker

# --- НАЛАШТУВАННЯ ---
MYSQL_CONFIG = {
    'user': 'admin',
    'password': 'qwerty1234',
    'host': 'localhost',
    'database': 'RealEstateDB'
}

MONGO_URI = "mongodb://localhost:27017"
MONGO_DB_NAME = "RealEstateDB"
MONGO_COLL_NAME = "property_details_bench"

ITEMS_COUNT = 10000 
fake = Faker('uk_UA')

# --- ГЕНЕРАТОР ДАНИХ ---
def generate_fake_data(count):
    data = []
    print("🎲 Підготовка даних у пам'яті...")
    for i in range(count):
        # Гнучкі характеристики
        details = {
            "description": fake.sentence(),
            "area": round(random.uniform(30.0, 200.0), 2),
            "specs": {
                "rooms": random.randint(1, 5),
                "floor": random.randint(1, 20),
                "year_built": random.randint(1990, 2023)
            },
            "features": random.sample(["Паркінг", "Балкон", "Охорона", "Wi-Fi", "Меблі"], k=random.randint(1, 3))
        }
        
        # Основні поля для MySQL
        # ВИПРАВЛЕННЯ: address_id тепер унікальний (i + 1)
        sql_part = {
            "title": fake.catch_phrase(),
            "address_id": i + 1, 
            "type_id": 1,    
            "status_id": 1,  
            "owner_id": 1    
        }
        
        data.append((sql_part, details))
    return data

# --- ДОПОМІЖНА: СТВОРЕННЯ АДРЕС ---
def populate_addresses(cursor, conn, count):
    print(f"🏗️ Створення {count} унікальних адрес у БД...")
    
    query = """
        INSERT INTO Addresses (region, city, street, building_number, created_by)
        VALUES ('Test Region', 'Kyiv', 'Test Street', %s, 1)
    """
    
    # Генеруємо список номерів будинків, щоб вставити пакетно
    values = [(str(i),) for i in range(1, count + 1)]
    
    cursor.executemany(query, values)
    conn.commit()
    print("✅ Адреси створено.")

# --- ОЧИЩЕННЯ БАЗ ---
def clear_databases(cursor, mongo_coll):
    print("🧹 Очищення таблиць та колекцій...")
    
    cursor.execute("SET FOREIGN_KEY_CHECKS = 0")
    
    # Видаляємо тригер, щоб дозволити DELETE
    cursor.execute("DROP TRIGGER IF EXISTS trg_Properties_BeforeDelete_PreventHardDelete")
    
    # Очищаємо Properties
    cursor.execute("DELETE FROM Properties")
    cursor.execute("ALTER TABLE Properties AUTO_INCREMENT = 1")

    # Очищаємо Addresses (тепер це обов'язково)
    cursor.execute("DELETE FROM Addresses")
    cursor.execute("ALTER TABLE Addresses AUTO_INCREMENT = 1")
    
    # Відновлюємо тригер
    recreate_trigger_sql = """
    CREATE TRIGGER trg_Properties_BeforeDelete_PreventHardDelete
    BEFORE DELETE ON Properties
    FOR EACH ROW
    BEGIN
        SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'Жорстке видалення заборонено. Використовуйте процедуру sp_SoftDelete_Property.';
    END;
    """
    cursor.execute(recreate_trigger_sql)
    
    cursor.execute("SET FOREIGN_KEY_CHECKS = 1")
    
    mongo_coll.delete_many({})
    print("Очищення завершено.\n")

# --- ТЕСТ 1: MySQL Native JSON ---
def benchmark_mysql_json(cursor, conn, dataset):
    print(f"--- 🚀 ТЕСТ 1: MySQL Native JSON ({ITEMS_COUNT} записів) ---")
    
    start_time = time.time()
    
    query = """
        INSERT INTO Properties 
        (title, address_id, property_type_id, status_id, owner_client_id, json_details, created_by)
        VALUES (%s, %s, %s, %s, %s, %s, 1)
    """
    
    values = []
    for sql_part, details in dataset:
        json_str = json.dumps(details)
        values.append((
            sql_part['title'], sql_part['address_id'], sql_part['type_id'], 
            sql_part['status_id'], sql_part['owner_id'], json_str
        ))
        
    cursor.executemany(query, values)
    conn.commit()
    
    duration = time.time() - start_time
    print(f"✅ Запис завершено за: {duration:.4f} сек")
    return duration

def benchmark_search_mysql_json(cursor):
    print("--- 🔍 ПОШУК MySQL JSON ---")
    start_time = time.time()
    
    # Знайти квартири площею > 50, де є "Паркінг"
    query = """
        SELECT id, title FROM Properties 
        WHERE json_details->>'$.area' > 50 
        AND JSON_CONTAINS(json_details->'$.features', '"Паркінг"')
    """
    cursor.execute(query)
    results = cursor.fetchall()
    
    duration = time.time() - start_time
    print(f"✅ Знайдено {len(results)} записів за: {duration:.4f} сек")
    return duration

# --- ТЕСТ 2: Polyglot (MySQL + MongoDB) ---
def benchmark_polyglot(cursor, conn, mongo_coll, dataset):
    print(f"\n--- 🚀 ТЕСТ 2: Polyglot Persistence ({ITEMS_COUNT} записів) ---")
    
    start_time = time.time()
    
    # 1. Вставка в Mongo
    mongo_docs = []
    for _, details in dataset:
        mongo_docs.append(details)
    
    mongo_result = mongo_coll.insert_many(mongo_docs)
    inserted_ids = mongo_result.inserted_ids
    
    # 2. Вставка в MySQL
    mysql_values = []
    for i, (sql_part, _) in enumerate(dataset):
        mongo_id_str = str(inserted_ids[i])
        mysql_values.append((
            sql_part['title'], sql_part['address_id'], sql_part['type_id'], 
            sql_part['status_id'], sql_part['owner_id'], mongo_id_str
        ))
        
    query = """
        INSERT INTO Properties 
        (title, address_id, property_type_id, status_id, owner_client_id, mongo_details_id, created_by)
        VALUES (%s, %s, %s, %s, %s, %s, 1)
    """
    
    cursor.executemany(query, mysql_values)
    conn.commit()
    
    duration = time.time() - start_time
    print(f"✅ Запис завершено за: {duration:.4f} сек")
    return duration

def benchmark_search_polyglot(cursor, mongo_coll):
    print("--- 🔍 ПОШУК Polyglot (App-side Join) ---")
    start_time = time.time()
    
    # 1. Пошук в Mongo
    mongo_query = {
        "area": {"$gt": 50},
        "features": "Паркінг"
    }
    
    mongo_cursor = mongo_coll.find(mongo_query, {"_id": 1})
    target_ids = [str(doc["_id"]) for doc in mongo_cursor]
    
    if not target_ids:
        print("Нічого не знайдено")
        return time.time() - start_time

    # 2. Пошук в MySQL за ID
    format_strings = ','.join(['%s'] * len(target_ids))
    sql_query = f"SELECT id, title FROM Properties WHERE mongo_details_id IN ({format_strings})"
    
    cursor.execute(sql_query, tuple(target_ids))
    results = cursor.fetchall()
    
    duration = time.time() - start_time
    print(f"✅ Знайдено {len(results)} записів за: {duration:.4f} сек")
    return duration


# --- MAIN ---
def main():
    try:
        mysql_conn = mysql.connector.connect(**MYSQL_CONFIG)
        cursor = mysql_conn.cursor()
        
        mongo_client = MongoClient(MONGO_URI)
        mongo_db = mongo_client[MONGO_DB_NAME]
        mongo_coll = mongo_db[MONGO_COLL_NAME]
        
        dataset = generate_fake_data(ITEMS_COUNT)
        
        # --- ТЕСТ 1 ---
        clear_databases(cursor, mongo_coll)
        # ВАЖЛИВО: Створюємо адреси перед кожним тестом, бо clear їх видаляє
        populate_addresses(cursor, mysql_conn, ITEMS_COUNT) 
        
        t1_write = benchmark_mysql_json(cursor, mysql_conn, dataset)
        t1_read = benchmark_search_mysql_json(cursor)
        
        # --- ТЕСТ 2 ---
        clear_databases(cursor, mongo_coll)
        populate_addresses(cursor, mysql_conn, ITEMS_COUNT) # Створюємо адреси знову
        
        t2_write = benchmark_polyglot(cursor, mysql_conn, mongo_coll, dataset)
        t2_read = benchmark_search_polyglot(cursor, mongo_coll)
        
        # --- ПІДСУМКИ ---
        print("\n" + "="*30)
        print("📊 РЕЗУЛЬТАТИ БЕНЧМАРКУ")
        print("="*30)
        print(f"{'Операція':<20} | {'MySQL JSON':<10} | {'Polyglot':<10}")
        print("-" * 50)
        print(f"{'Вставка (Write)':<20} | {t1_write:.4f} s   | {t2_write:.4f} s")
        print(f"{'Пошук (Read)':<20} | {t1_read:.4f} s   | {t2_read:.4f} s")
        print("-" * 50)

    except Exception as e:
        print(f"Error: {e}")
    finally:
        if 'mysql_conn' in locals() and mysql_conn.is_connected():
            cursor.close()
            mysql_conn.close()
        if 'mongo_client' in locals():
            mongo_client.close()

if __name__ == "__main__":
    main()