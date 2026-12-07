import sqlite3
import secrets
import string

def generate_unique_keys(count=3500):
    conn = sqlite3.connect('elite_study.db')
    c = conn.cursor()
    
    c.execute('''CREATE TABLE IF NOT EXISTS access_keys (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    key_code TEXT UNIQUE NOT NULL,
                    is_used INTEGER DEFAULT 0,
                    used_by TEXT DEFAULT NULL
                )''')
    
    chars = string.ascii_uppercase + string.digits
    generated = set()
    
    while len(generated) < count:
        part1 = ''.join(secrets.choice(chars) for _ in range(4))
        part2 = ''.join(secrets.choice(chars) for _ in range(4))
        code = f"ELITE-{part1}-{part2}"
        generated.add(code)
        
    keys_list = list(generated)
    for k in keys_list:
        try:
            c.execute("INSERT INTO access_keys (key_code) VALUES (?)", (k,))
        except sqlite3.IntegrityError:
            pass
            
    conn.commit()
    conn.close()
    
    with open("all_3500_keys.txt", "w") as f:
        for idx, k in enumerate(keys_list, 1):
            f.write(f"{idx}. {k}\n")
            
    print(f"Success! {len(keys_list)} keys database mein add ho gayi hain aur 'all_3500_keys.txt' mein save hain.")

if __name__ == "__main__":
    generate_unique_keys(3500)