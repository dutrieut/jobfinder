"""The words of a CV that are not the user's: the titles of the sections, the
months, "present". By language, handed to the layouts as data so that a layout
holds no text of its own."""

from dataclasses import dataclass
from typing import Literal

from jobfinder.config import CvSection

Language = Literal["en", "fr"]


@dataclass(frozen=True, slots=True)
class Labels:
    sections: dict[CvSection, str]
    months: list[str]
    present: str  # the end of an ongoing entry
    stack: str  # before the technologies of an entry


LABELS: dict[Language, Labels] = {
    "en": Labels(
        sections={
            "summary": "Summary",
            "experience": "Work experience",
            "projects": "Personal projects",
            "skills": "Technical skills",
            "education": "Education",
            "certifications": "Certifications",
            "languages": "Languages",
            "interests": "Interests",
        },
        months=[
            "January",
            "February",
            "March",
            "April",
            "May",
            "June",
            "July",
            "August",
            "September",
            "October",
            "November",
            "December",
        ],
        present="Present",
        stack="Stack",
    ),
    "fr": Labels(
        sections={
            "summary": "Profil",
            "experience": "Expérience professionnelle",
            "projects": "Projets personnels",
            "skills": "Compétences techniques",
            "education": "Formation",
            "certifications": "Certifications",
            "languages": "Langues",
            "interests": "Centres d'intérêt",
        },
        months=[
            "Janvier",
            "Février",
            "Mars",
            "Avril",
            "Mai",
            "Juin",
            "Juillet",
            "Août",
            "Septembre",
            "Octobre",
            "Novembre",
            "Décembre",
        ],
        present="Aujourd'hui",
        stack="Stack",
    ),
}
