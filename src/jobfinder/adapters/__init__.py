from jobfinder.adapters.ashbyhq import AshbyAdapter
from jobfinder.adapters.base import Adapter
from jobfinder.adapters.greenhouse import GreenhouseAdapter
from jobfinder.adapters.lever import LeverAdapter
from jobfinder.adapters.smartrecruiters import SmartRecruitersAdapter

ADAPTERS: dict[str, Adapter] = {
    "ashbyhq": AshbyAdapter(),
    "greenhouse": GreenhouseAdapter(),
    "lever": LeverAdapter(),
    "smartrecruiters": SmartRecruitersAdapter(),
}

__all__ = ["ADAPTERS"]
