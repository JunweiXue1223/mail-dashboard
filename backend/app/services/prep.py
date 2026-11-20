"""Layer 3: mock-interview prep grounded in the candidate's resume."""
from __future__ import annotations

from dataclasses import replace

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import InterviewPrep, Job, User
from app.services.ai import AIProvider, PrepInput
from app.services.search import SearchClient, company_queries, format_insights

MAX_ATTEMPTS = 2  # one retry with feedback when the model cites evidence not in the resume
RESULTS_PER_QUERY = 3


class PrepError(Exception):
    """Prep could not be produced; the message is safe to show the user."""


async def has_prep(session: AsyncSession, job_id) -> bool:
    return bool(await session.scalar(select(exists().where(InterviewPrep.job_id == job_id))))


async def generate_prep(
    session: AsyncSession, job: Job, provider: AIProvider, search: SearchClient
) -> InterviewPrep:
    user = await session.get_one(User, job.user_id)
    if not (user.resume_text or "").strip():
        raise PrepError("no resume on file; upload one to generate interview prep")

    hits = []
    for query in company_queries(job.company_name, job.position_title):
        hits.extend(await search.search(query, RESULTS_PER_QUERY))
    insights = format_insights(hits)

    data = PrepInput(
        company=job.company_name, title=job.position_title,
        resume=user.resume_text, insights=insights,
    )
    for _ in range(MAX_ATTEMPTS):
        content = await provider.interview_prep(data)
        bad = content.ungrounded(user.resume_text)
        numbers = content.unsupported_numbers(user.resume_text)
        if not bad and not numbers:
            break
        data = replace(
            data,
            rejected_evidence=tuple(q.resume_evidence for q in bad),
            unsupported_numbers=tuple(numbers),
        )
    else:
        if data.rejected_evidence:  # evidence that isn't in the resume is a hard failure
            cited = "; ".join(data.rejected_evidence)
            raise PrepError(f"model kept citing experience not found in the resume: {cited}")
        # Only invented figures remain: keep the prep, blank those figures out.
        content = content.with_numbers_masked(list(data.unsupported_numbers))

    prep = InterviewPrep(
        job_id=job.id,
        questions_and_answers=content.model_dump(mode="json"),
        company_insights=insights or None,
        model=provider.prep_model,
    )
    session.add(prep)
    await session.flush()
    return prep
