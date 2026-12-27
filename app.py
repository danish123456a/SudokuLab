from flask import Flask, render_template, request, jsonify
from flask_socketio import SocketIO, emit, join_room, leave_room
import sqlite3
import json
import random
import secrets
import string
import time
import os
from pathlib import Path

# ========================================
# 1. FLASK APPLICATION
# ========================================

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get(
    "SECRET_KEY",
    secrets.token_hex(32)
)

socketio = SocketIO(
    app,
    cors_allowed_origins="*",
    async_mode="threading"
)

DATABASE = Path(__file__).with_name("sudoku.db")


# ========================================
# 2. DATABASE CONNECTION
# ========================================

def get_db_connection():
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    return connection


def create_database():
    connection = get_db_connection()

    connection.execute("""
        CREATE TABLE IF NOT EXISTS games (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            difficulty TEXT NOT NULL,
            completion_time INTEGER NOT NULL,
            mistakes INTEGER NOT NULL,
            result TEXT NOT NULL,
            played_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    connection.execute("""
        CREATE TABLE IF NOT EXISTS saved_games (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            game_data TEXT NOT NULL,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    connection.execute("""
        CREATE TABLE IF NOT EXISTS achievements (
            achievement_id TEXT PRIMARY KEY,
            unlocked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    connection.commit()
    connection.close()


# Initialize database once when the application starts
create_database()


# ========================================
# 3. ACHIEVEMENTS
# ========================================

ACHIEVEMENTS = {
    "first_win": {
        "name": "First Victory",
        "description": "Complete your first Sudoku game."
    },
    "five_wins": {
        "name": "Getting Started",
        "description": "Win five Sudoku games."
    },
    "perfect_game": {
        "name": "Perfect Game",
        "description": "Complete a game without mistakes."
    },
    "hard_champion": {
        "name": "Hard Mode Champion",
        "description": "Complete a Hard difficulty game."
    }
}


def unlock_achievement(connection, achievement_id):
    connection.execute("""
        INSERT OR IGNORE INTO achievements (achievement_id)
        VALUES (?)
    """, (achievement_id,))


# ========================================
# 4. SINGLE-PLAYER ROUTES
# ========================================

@app.route("/")
def home():
    return render_template("index.html")


@app.route("/dashboard")
def dashboard():
    return render_template("dashboard.html")


@app.route("/api/games", methods=["POST"])
def save_game():
    data = request.get_json(silent=True) or {}

    difficulty = data.get("difficulty", "Easy")
    completion_time = data.get("completion_time")
    mistakes = data.get("mistakes")

    if difficulty not in ["Easy", "Medium", "Hard"]:
        return jsonify({"error": "Invalid difficulty"}), 400

    if type(completion_time) is not int or completion_time < 0:
        return jsonify({"error": "Invalid completion time"}), 400

    if type(mistakes) is not int or mistakes < 0:
        return jsonify({"error": "Invalid mistakes count"}), 400

    connection = get_db_connection()

    cursor = connection.execute("""
        INSERT INTO games
        (difficulty, completion_time, mistakes, result)
        VALUES (?, ?, ?, ?)
    """, (difficulty, completion_time, mistakes, "Won"))

    game_id = cursor.lastrowid

    total_wins = connection.execute("""
        SELECT COUNT(*) AS total
        FROM games
        WHERE result = 'Won'
    """).fetchone()["total"]

    if total_wins >= 1:
        unlock_achievement(connection, "first_win")

    if total_wins >= 5:
        unlock_achievement(connection, "five_wins")

    if mistakes == 0:
        unlock_achievement(connection, "perfect_game")

    if difficulty == "Hard":
        unlock_achievement(connection, "hard_champion")

    connection.execute("DELETE FROM saved_games WHERE id = 1")

    connection.commit()
    connection.close()

    return jsonify({
        "message": "Game saved successfully",
        "game_id": game_id
    }), 201


@app.route("/api/stats")
def get_stats():
    connection = get_db_connection()

    stats = connection.execute("""
        SELECT
            COUNT(*) AS total_games,
            COALESCE(AVG(completion_time), 0) AS average_time,
            COALESCE(AVG(mistakes), 0) AS average_mistakes,
            COALESCE(MIN(completion_time), 0) AS best_time
        FROM games
        WHERE result = 'Won'
    """).fetchone()

    difficulty_rows = connection.execute("""
        SELECT
            difficulty,
            COUNT(*) AS total_games,
            COALESCE(AVG(completion_time), 0) AS average_time,
            COALESCE(AVG(mistakes), 0) AS average_mistakes,
            COALESCE(MIN(completion_time), 0) AS best_time
        FROM games
        WHERE result = 'Won'
        GROUP BY difficulty
    """).fetchall()

    connection.close()

    difficulty_stats = {}

    for row in difficulty_rows:
        difficulty_stats[row["difficulty"]] = {
            "total_games": row["total_games"],
            "average_time": round(row["average_time"], 2),
            "average_mistakes": round(row["average_mistakes"], 2),
            "best_time": row["best_time"]
        }

    return jsonify({
        "total_games": stats["total_games"],
        "average_time": round(stats["average_time"], 2),
        "average_mistakes": round(stats["average_mistakes"], 2),
        "best_time": stats["best_time"],
        "difficulty_stats": difficulty_stats
    })


@app.route("/api/games")
def get_games():
    connection = get_db_connection()

    games = connection.execute("""
        SELECT id, difficulty, completion_time, mistakes, played_at
        FROM games
        WHERE result = 'Won'
        ORDER BY id DESC
    """).fetchall()

    connection.close()

    return jsonify([
        {
            "id": game["id"],
            "difficulty": game["difficulty"],
            "completion_time": game["completion_time"],
            "mistakes": game["mistakes"],
            "played_at": game["played_at"]
        }
        for game in games
    ])


@app.route("/api/achievements")
def get_achievements():
    connection = get_db_connection()

    unlocked_rows = connection.execute("""
        SELECT achievement_id, unlocked_at
        FROM achievements
    """).fetchall()

    connection.close()

    unlocked = {
        row["achievement_id"]: row["unlocked_at"]
        for row in unlocked_rows
    }

    result = []

    for achievement_id, details in ACHIEVEMENTS.items():
        result.append({
            "id": achievement_id,
            "name": details["name"],
            "description": details["description"],
            "unlocked": achievement_id in unlocked,
            "unlocked_at": unlocked.get(achievement_id)
        })

    return jsonify(result)


@app.route("/api/saved-game", methods=["GET"])
def get_saved_game():
    connection = get_db_connection()

    saved = connection.execute("""
        SELECT game_data, updated_at
        FROM saved_games
        WHERE id = 1
    """).fetchone()

    connection.close()

    if saved is None:
        return jsonify({"saved_game": None})

    return jsonify({
        "saved_game": json.loads(saved["game_data"]),
        "updated_at": saved["updated_at"]
    })


@app.route("/api/saved-game", methods=["POST"])
def save_progress():
    data = request.get_json(silent=True) or {}

    difficulty = data.get("difficulty")

    if difficulty not in ["Easy", "Medium", "Hard"]:
        return jsonify({"error": "Invalid difficulty"}), 400

    for field in ["puzzle", "solution", "values", "notes"]:
        if field not in data:
            return jsonify({"error": f"Missing {field} data"}), 400

    puzzle = data["puzzle"]
    solution = data["solution"]
    values = data["values"]
    notes = data["notes"]

    grids = [puzzle, solution, values, notes]

    if not all(isinstance(grid, list) and len(grid) == 9
               for grid in grids):
        return jsonify({"error": "Invalid Sudoku grid"}), 400

    if not all(
        all(isinstance(row, list) and len(row) == 9 for row in grid)
        for grid in grids
    ):
        return jsonify({"error": "Each Sudoku row must have 9 cells"}), 400

    seconds = data.get("seconds", 0)
    mistakes = data.get("mistakes", 0)
    hints_used = data.get("hints_used", 0)

    if any(type(value) is not int or value < 0
           for value in [seconds, mistakes, hints_used]):
        return jsonify({"error": "Invalid game statistics"}), 400

    game_data = json.dumps(data)

    connection = get_db_connection()

    connection.execute("""
        INSERT INTO saved_games (id, game_data, updated_at)
        VALUES (1, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(id) DO UPDATE SET
            game_data = excluded.game_data,
            updated_at = CURRENT_TIMESTAMP
    """, (game_data,))

    connection.commit()
    connection.close()

    return jsonify({"message": "Progress saved successfully"})


@app.route("/api/saved-game", methods=["DELETE"])
def delete_saved_game():
    connection = get_db_connection()

    connection.execute("DELETE FROM saved_games WHERE id = 1")

    connection.commit()
    connection.close()

    return jsonify({"message": "Saved game deleted"})



# ========================================
# 5. MULTIPLAYER ROOM STORAGE
# ========================================

multiplayer_rooms = {}

SOLUTION_GRID = [
    "534678912",
    "672195348",
    "198342567",
    "859761423",
    "426853791",
    "713924856",
    "961537284",
    "287419635",
    "345286179"
]

PUZZLE_BLANKS = {
    "Easy": 30,
    "Medium": 42,
    "Hard": 51
}

MAX_HINTS = 3
HINT_PENALTY = 30
MISTAKE_PENALTY = 15

def create_room_code():
    characters = string.ascii_uppercase + string.digits

    while True:
        code = "".join(
            secrets.choice(characters) for _ in range(6)
        )

        if code not in multiplayer_rooms:
            return code

def generate_multiplayer_puzzle(difficulty):
    # Start with a valid completed Sudoku grid.
    base = [list(row) for row in SOLUTION_GRID]

    # Randomly change the digit labels.
    digits = list("123456789")
    shuffled_digits = digits.copy()
    random.shuffle(shuffled_digits)

    digit_map = dict(zip(digits, shuffled_digits))

    base = [
        [digit_map[value] for value in row]
        for row in base
    ]

    # Shuffle rows within each horizontal band.
    row_order = []

    bands = [0, 1, 2]
    random.shuffle(bands)

    for band in bands:
        rows = [0, 1, 2]
        random.shuffle(rows)

        for row in rows:
            row_order.append(band * 3 + row)

    # Shuffle columns within each vertical stack.
    col_order = []

    stacks = [0, 1, 2]
    random.shuffle(stacks)

    for stack in stacks:
        cols = [0, 1, 2]
        random.shuffle(cols)

        for col in cols:
            col_order.append(stack * 3 + col)

    solution = [
        "".join(
            base[row][col]
            for col in col_order
        )
        for row in row_order
    ]

    # Randomly transpose the grid.
    if random.choice([True, False]):
        solution = [
            "".join(solution[row][col] for row in range(9))
            for col in range(9)
        ]

    # Remove selected cells to create the puzzle.
    cells = list(range(81))
    random.shuffle(cells)

    blank_count = PUZZLE_BLANKS[difficulty]
    blank_cells = set(cells[:blank_count])

    puzzle = []

    for row in range(9):
        puzzle_row = ""

        for col in range(9):
            index = row * 9 + col

            if index in blank_cells:
                puzzle_row += "0"
            else:
                puzzle_row += solution[row][col]

        puzzle.append(puzzle_row)

    return puzzle, solution

def create_player(name, puzzle):
    return {
        "name": name,
        "status": "Waiting",
        "finished": False,
        "hints_used": 0,
        "mistakes": 0,
        "penalty_seconds": 0,

        # Individual pause-time tracking
        "paused_seconds": 0,
        "pause_started_at": None,

        "board": [
            [int(value) for value in row]
            for row in puzzle
        ],

        "adjusted_time": None
    }

def get_public_players(room):
    players = []

    for player in room["players"].values():
        players.append({
            "name": player["name"],
            "status": player["status"],
            "hints_used": player["hints_used"],
            "mistakes": player["mistakes"],
            "penalty_seconds": player["penalty_seconds"],
            "adjusted_time": player["adjusted_time"]
        })

    return players

def valid_submitted_board(board):
    if not isinstance(board, list) or len(board) != 9:
        return False

    for row in board:
        if not isinstance(row, list) or len(row) != 9:
            return False

        for value in row:
            if type(value) is not int or value < 0 or value > 9:
                return False

    return True

def board_has_valid_clues(board, puzzle):
    for row in range(9):
        for col in range(9):
            original = int(puzzle[row][col])

            if original != 0 and board[row][col] != original:
                return False

    return True

def broadcast_players(room_code, room):
    socketio.emit(
        "players_updated",
        {"players": get_public_players(room)},
        to=room_code
    )

# ========================================
# 6. CREATE MULTIPLAYER ROOM
# ========================================

@socketio.on("create_room")
def handle_create_room(data):
    data = data or {}

    name = str(data.get("name", "Player 1")).strip()[:20]
    difficulty = data.get("difficulty", "Easy")

    if not name:
        name = "Player 1"

    if difficulty not in PUZZLE_BLANKS:
        emit("room_error", {
            "message": "Please select a valid difficulty."
        })
        return

    room_code = create_room_code()

    puzzle, solution = generate_multiplayer_puzzle(difficulty)

    multiplayer_rooms[room_code] = {
        "difficulty": difficulty,
        "puzzle": puzzle,
        "solution": solution,
        "players": {
            request.sid: create_player(name, puzzle)
        },
        "started": False,
        "finished": False,
        "started_at": None
    }

    join_room(room_code)

    emit("room_created", {
        "room_code": room_code,
        "player_name": name,
        "difficulty": difficulty,
        "players": get_public_players(multiplayer_rooms[room_code])
    })

# ========================================
# 7. JOIN MULTIPLAYER ROOM
# ========================================

@socketio.on("join_room")
def handle_join_room(data):
    data = data or {}

    room_code = str(data.get("room_code", "")).strip().upper()
    name = str(data.get("name", "Player 2")).strip()[:20]

    if not name:
        name = "Player 2"

    room = multiplayer_rooms.get(room_code)

    if room is None:
        emit("room_error", {
            "message": "Room not found. Check the room code."
        })
        return

    if room["finished"] or room["started"]:
        emit("room_error", {
            "message": "This match has already started or finished."
        })
        return

    if len(room["players"]) >= 2:
        emit("room_error", {
            "message": "This room is already full."
        })
        return

    room["players"][request.sid] = create_player(name, room["puzzle"])

    join_room(room_code)

    emit("room_joined", {
        "room_code": room_code,
        "player_name": name,
        "difficulty": room["difficulty"]
    })

    room["started"] = True
    room["started_at"] = time.monotonic()

    socketio.emit("match_started", {
        "room_code": room_code,
        "difficulty": room["difficulty"],
        "puzzle": room["puzzle"],
        "players": get_public_players(room)
    }, to=room_code)

# ========================================
# 8. UPDATE PLAYER STATUS
# ========================================

@socketio.on("player_status")
def handle_player_status(data):
    data = data or {}

    room_code = str(data.get("room_code", "")).strip().upper()
    room = multiplayer_rooms.get(room_code)

    if room is None or request.sid not in room["players"]:
        return

    if not room["started"] or room["finished"]:
        return

    player = room["players"][request.sid]
    new_status = data.get("status")

    if new_status not in ["Playing", "Paused"]:
        return

    # Do nothing if status has not changed
    if player["status"] == new_status:
        return

    current_time = time.monotonic()

    if new_status == "Paused":
        # Start recording this player's pause
        player["pause_started_at"] = current_time

    elif new_status == "Playing":
        # Add the completed pause duration
        if player["pause_started_at"] is not None:
            pause_duration = (
                current_time - player["pause_started_at"]
            )

            player["paused_seconds"] += pause_duration
            player["pause_started_at"] = None

    player["status"] = new_status

    broadcast_players(room_code, room)

# ========================================
# 9. SYNC PLAYER BOARD
# ========================================

@socketio.on("update_player_board")
def handle_update_player_board(data):
    data = data or {}

    room_code = str(data.get("room_code", "")).strip().upper()
    board = data.get("board")

    room = multiplayer_rooms.get(room_code)

    if room is None or request.sid not in room["players"]:
        return

    if not room["started"] or room["finished"]:
        return

    player = room["players"][request.sid]

    if player["finished"]:
        return

    if not valid_submitted_board(board):
        emit("room_error", {
            "message": "Invalid Sudoku board."
        })
        return

    if not board_has_valid_clues(board, room["puzzle"]):
        emit("room_error", {
            "message": "Original puzzle numbers cannot be changed."
        })
        return

    player["board"] = [row.copy() for row in board]

# ========================================
# 10. REQUEST A HINT
# ========================================

@socketio.on("request_hint")
def handle_request_hint(data):
    data = data or {}

    room_code = str(data.get("room_code", "")).strip().upper()
    room = multiplayer_rooms.get(room_code)

    if room is None or request.sid not in room["players"]:
        emit("room_error", {
            "message": "Room no longer exists."
        })
        return

    if not room["started"] or room["finished"]:
        return

    player = room["players"][request.sid]

    if player["finished"]:
        return

    if player["hints_used"] >= MAX_HINTS:
        emit("hint_rejected", {
            "message": "You have used all 3 hints."
        })
        return

    empty_cells = []

    for row in range(9):
        for col in range(9):
            if (
                int(room["puzzle"][row][col]) == 0
                and player["board"][row][col] == 0
            ):
                empty_cells.append((row, col))

    if not empty_cells:
        emit("hint_rejected", {
            "message": "No empty cells available for a hint."
        })
        return

    row, col = random.choice(empty_cells)
    value = int(room["solution"][row][col])

    # Update the server-side board.
    player["board"][row][col] = value

    player["hints_used"] += 1
    player["penalty_seconds"] += HINT_PENALTY

    emit("hint_received", {
        "row": row,
        "col": col,
        "value": value,
        "hints_used": player["hints_used"],
        "penalty_seconds": player["penalty_seconds"]
    })

    broadcast_players(room_code, room)

# ========================================
# 11. CHECK MULTIPLAYER ANSWERS
# ========================================

@socketio.on("check_multiplayer_board")
def handle_check_multiplayer_board(data):
    data = data or {}

    room_code = str(data.get("room_code", "")).strip().upper()
    room = multiplayer_rooms.get(room_code)

    if room is None or request.sid not in room["players"]:
        emit("room_error", {
            "message": "Room no longer exists."
        })
        return

    if not room["started"] or room["finished"]:
        return

    player = room["players"][request.sid]

    if player["finished"]:
        return

    board = player["board"]
    solution = room["solution"]
    puzzle = room["puzzle"]

    if not board_has_valid_clues(board, puzzle):
        emit("answer_rejected", {
            "message": "Original puzzle numbers cannot be changed."
        })
        return

    wrong_cells = 0
    empty_cells = 0

    for row in range(9):
        for col in range(9):
            if board[row][col] == 0:
                empty_cells += 1

            elif board[row][col] != int(solution[row][col]):
                wrong_cells += 1

    if wrong_cells > 0:
        player["mistakes"] += wrong_cells
        player["penalty_seconds"] += wrong_cells * MISTAKE_PENALTY

        emit("board_checked", {
            "wrong": wrong_cells,
            "empty": empty_cells,
            "mistakes": player["mistakes"],
            "penalty_seconds": player["penalty_seconds"],
            "message": (
                f"{wrong_cells} incorrect cell(s). "
                f"+{wrong_cells * MISTAKE_PENALTY} seconds penalty."
            )
        })

        broadcast_players(room_code, room)
        return

    if empty_cells > 0:
        emit("board_checked", {
            "wrong": 0,
            "empty": empty_cells,
            "mistakes": player["mistakes"],
            "penalty_seconds": player["penalty_seconds"],
            "message": "Correct so far! Keep going."
        })
        return

    if player["status"] == "Paused":
        emit("board_checked", {
            "message": "Resume your game before submitting your answer.",
            "mistakes": player["mistakes"],
            "hints_used": player["hints_used"]
        })
        return

    # Calculate this player's active playing time.
    current_time = time.monotonic()

    elapsed = current_time - room["started_at"]

    total_paused = player["paused_seconds"]

    # Include the current pause if the player is still paused.
    if player["pause_started_at"] is not None:
        total_paused += (
            current_time - player["pause_started_at"]
        )

    active_time = max(0, elapsed - total_paused)

    adjusted_time = (
        int(active_time) + player["penalty_seconds"]
    )

    player["finished"] = True
    player["status"] = "Winner"
    player["adjusted_time"] = adjusted_time

    room["finished"] = True

    for sid, opponent in room["players"].items():
        if sid != request.sid:
            opponent["status"] = "Lost"

    winner_name = player["name"]

    socketio.emit("match_finished", {
        "winner": winner_name,
        "winner_time": adjusted_time,
        "players": get_public_players(room),
        "message": f"{winner_name} wins the match!"
    }, to=room_code)

# ========================================
# 12. LEAVE ROOM
# ========================================

@socketio.on("leave_multiplayer_room")
def handle_leave_room(data):
    data = data or {}

    room_code = str(data.get("room_code", "")).strip().upper()
    room = multiplayer_rooms.get(room_code)

    if room is None:
        return

    if request.sid in room["players"]:
        player = room["players"].pop(request.sid)

        leave_room(room_code)

        socketio.emit("opponent_left", {
            "message": f"{player['name']} has left the room."
        }, to=room_code)

    if not room["players"]:
        multiplayer_rooms.pop(room_code, None)

# ========================================
# 13. HANDLE PLAYER DISCONNECTION
# ========================================

@socketio.on("disconnect")
def handle_disconnect(reason=None):
    for room_code, room in list(multiplayer_rooms.items()):

        if request.sid in room["players"]:
            player = room["players"].pop(request.sid)

            socketio.emit("opponent_left", {
                "message": f"{player['name']} disconnected."
            }, to=room_code)

            if not room["players"]:
                multiplayer_rooms.pop(room_code, None)

# ========================================
# 14. RUN APPLICATION
# ========================================

if __name__ == "__main__":
    socketio.run(
        app,
        debug=True,
        host="127.0.0.1",
        port=5000,
        allow_unsafe_werkzeug=True
    )