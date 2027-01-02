"""Replace a user's calendar with sample events around today.

`uv run python -m agents.personal_assistant.sample_calendar [NAME]` (the default user without a name).
"""

import sys
from datetime import date, timedelta

from agents.personal_assistant.db import db, get_or_create_user

today = date.today()
monday = today - timedelta(days=today.weekday())  # of this week

# (first day, days after it, start, end, title); 00:00 to 00:00 is all day
EVENTS = [
    (today, 0, '09:30', '10:00', 'Team standup'),
    (today, 0, '12:30', '13:30', 'Lunch with Priya'),
    (today, 0, '18:00', '19:00', 'Gym'),
    (today, 1, '10:00', '11:00', 'Dentist'),
    (today, 1, '19:30', '21:30', 'Dinner at Luca'),
    (today, -1, '14:00', '15:00', 'Project review'),
    (today, -1, '20:00', '22:00', 'Movie night'),
    (monday, 5, '11:00', '13:00', 'Brunch with Sam'),
    (monday, 5, '15:00', '17:00', 'Farmers market'),
    (monday, 6, '09:00', '12:00', 'Hike'),
    (monday, 6, '18:00', '19:00', 'Call parents'),
    (monday, -7, '10:00', '11:00', 'Quarterly planning'),
    (monday, -5, '13:00', '14:00', 'Coffee with Alex'),
    (monday, -3, '17:30', '19:30', 'Team drinks'),
    (monday, 7, '09:00', '09:30', 'Weekly sync'),
    (monday, 8, '15:00', '16:00', 'Doctor appointment'),
    (monday, 9, '12:00', '13:00', 'Lunch and learn'),
    (monday, 10, '19:00', '23:00', 'Concert'),
    (monday, 11, '16:00', '17:00', 'Design demo'),
    (today, 16, '08:00', '11:30', 'Flight to Seattle'),
    (today, 19, '17:00', '20:30', 'Flight home'),
    (today, 30, '00:00', '00:00', "Sam's birthday"),
    (today, 45, '10:00', '11:00', 'Car service'),
    (today, -14, '19:00', '22:00', 'Board games'),
    (today, -30, '09:00', '10:00', 'Annual checkup'),
]


def main() -> None:
    user = sys.argv[1] if len(sys.argv) > 1 else 'default'
    user_id = get_or_create_user(user)
    db.execute('DELETE FROM calendar WHERE userId = ?', [user_id])
    for first_day, offset, start, end, title in EVENTS:
        day = first_day + timedelta(days=offset)
        last_day = day if end > start else day + timedelta(days=1)
        db.execute(
            'INSERT INTO calendar (userId, title, startsAt, endsAt) VALUES (?, ?, ?, ?)',
            [user_id, title, f'{day} {start}', f'{last_day} {end}'],
        )
    print(f'{len(EVENTS)} sample events for {user}')


if __name__ == '__main__':
    main()
