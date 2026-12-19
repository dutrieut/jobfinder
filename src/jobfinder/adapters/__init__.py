from jobfinder.adapters.ashbyhq import AshbyAdapter
from jobfinder.adapters.base import Adapter
from jobfinder.adapters.eightfold import EightfoldAdapter
from jobfinder.adapters.greenhouse import GreenhouseAdapter
from jobfinder.adapters.homerun import HomerunAdapter
from jobfinder.adapters.lever import LeverAdapter
from jobfinder.adapters.smartrecruiters import SmartRecruitersAdapter
from jobfinder.adapters.teamtailor import TeamtailorAdapter
from jobfinder.adapters.welcomekit import WelcomekitAdapter
from jobfinder.adapters.workable import WorkableAdapter
from jobfinder.adapters.workday import WorkdayAdapter

ADAPTERS: dict[str, Adapter] = {
    "ashbyhq": AshbyAdapter(),
    "eightfold": EightfoldAdapter(),
    "greenhouse": GreenhouseAdapter(),
    "homerun": HomerunAdapter(),
    "lever": LeverAdapter(),
    "smartrecruiters": SmartRecruitersAdapter(),
    "teamtailor": TeamtailorAdapter(),
    "welcomekit": WelcomekitAdapter(),
    "workable": WorkableAdapter(),
    "workday": WorkdayAdapter(),
}

__all__ = ["ADAPTERS"]
