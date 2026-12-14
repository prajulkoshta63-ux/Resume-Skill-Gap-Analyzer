import csv
import random


OUTPUT_FILE = "backend/ml/dataset.csv"


def generate_match_score(
    skill_match,
    text_similarity,
    resume_length,
    jd_length
):
    """
    Generate a curated training target.

    The score is mainly influenced by skill match
    and text similarity, with small effects from
    document length.
    """

    score = (
        skill_match * 0.60
        + text_similarity * 0.30
    )

    # Small controlled length factor
    if resume_length >= 500:
        score += 3

    if jd_length >= 300:
        score += 2

    # Keep score between 0 and 100
    score = max(0, min(100, score))

    return round(score, 2)


def create_dataset():

    rows = []

    for _ in range(500):

        skill_match = random.randint(0, 100)

        text_similarity = round(
            random.uniform(5, 95),
            2
        )

        resume_length = random.randint(
            100,
            1500
        )

        jd_length = random.randint(
            100,
            1000
        )

        match_score = generate_match_score(
            skill_match,
            text_similarity,
            resume_length,
            jd_length
        )

        rows.append([
            skill_match,
            text_similarity,
            resume_length,
            jd_length,
            match_score
        ])

    with open(
        OUTPUT_FILE,
        "w",
        newline="",
        encoding="utf-8"
    ) as file:

        writer = csv.writer(file)

        writer.writerow([
            "skill_match",
            "text_similarity",
            "resume_length",
            "jd_length",
            "match_score"
        ])

        writer.writerows(rows)


if __name__ == "__main__":

    create_dataset()

    print(
        "Dataset created successfully:"
        f" {OUTPUT_FILE}"
    )