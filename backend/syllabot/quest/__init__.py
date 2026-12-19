"""Quest mode: turn course materials into game levels with coins, stars, a wrong-answer book,
self-set rewards (treasure chests), a daily streak and a study timer.

- bank.py      question bank schema (levels of questions), JSON load/save, answer checking
- progress.py  progress and reward rules, saved as one JSON file
- generate.py  write questions from ingested chunks with Claude, grounded in [S#] sources
"""

from syllabot.quest.bank import Level, Question, QuestionBank, check_answer, load_bank
from syllabot.quest.progress import Goal, Progress, load_progress

__all__ = ["Level", "Question", "QuestionBank", "check_answer", "load_bank", "Goal", "Progress", "load_progress"]
