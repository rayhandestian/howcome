import json


class Team:
    def __init__(self, record):
        self.name = record["name"]
        self.won = record["won"]
        self.played = record["won"] + record["lost"]

    def share(self):
        return self.won / self.played


with open("standings.json") as f:
    data = json.load(f)

teams = [Team(r) for r in data["teams"]]
for team in sorted(teams, key=lambda t: -t.won):
    print(f"{team.name:<10} {team.won:>2} of {team.played:<3} {team.share():>5.0%}")
