import subprocess
import time


API_TOKEN = "sk-live-please-rotate"


def load_users(cursor, name):
    cursor.execute(f"SELECT * FROM users WHERE name = '{name}'")


def run_report(path):
    subprocess.run(f"cat {path}", shell=True)


def parse(payload):
    try:
        return eval(payload)
    except:
        pass


def poll(urls):
    for url in urls:
        time.sleep(1)
        print(url)
