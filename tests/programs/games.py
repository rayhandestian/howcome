board = [" "] * 9
wins = [(0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6)]
def show():
    for r in range(0, 9, 3):
        print("|".join(board[r:r + 3]))
def winner():
    for x, y, z in wins:
        if board[x] == board[y] == board[z] != " ":
            return board[x]
    return None
moves = [4, 0, 2, 6, 3, 5, 1, 7, 8]
player = "X"
for m in moves:
    if board[m] != " ":
        continue
    board[m] = player
    if winner():
        break
    player = "O" if player == "X" else "X"
show()
print("winner:", winner())
def hangman(word, guesses):
    lives = 3
    shown = ["_"] * len(word)
    for g in guesses:
        if g in word:
            for i, c in enumerate(word):
                if c == g:
                    shown[i] = g
        else:
            lives -= 1
            if lives == 0:
                return "lost " + "".join(shown)
        if "_" not in shown:
            return "won with %d lives" % lives
    return "".join(shown)
print(hangman("banana", "abxn"), hangman("kiwi", "aeiou"))
