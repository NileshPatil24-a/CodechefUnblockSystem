"""Standalone MCP server (mcp 2.x) for CodeChef assessment operations.

Run with:
    python -m app.mcp.server
"""

from mcp.server.mcpserver import MCPServer

from app.automation.codechef import codechef_service
from app.database import SessionLocal, init_db
from app.models import Assessment, College, get_assessment_url

mcp = MCPServer("codechef-assessment-ops")


@mcp.tool()
def build_assessment_url(assessment_code: str) -> str:
    """Return the predictable CodeChef manage URL for an assessment code."""
    return get_assessment_url(assessment_code)


@mcp.tool()
def list_colleges_and_assessments(active_only: bool = True) -> list[dict]:
    """List registered colleges and their CodeChef assessments from the database."""
    init_db()
    db = SessionLocal()
    try:
        colleges = db.query(College).order_by(College.name.asc()).all()
        results = []
        for college in colleges:
            query = db.query(Assessment).filter(Assessment.college_id == college.id)
            if active_only:
                query = query.filter(Assessment.is_active.is_(True))
            assessments = query.order_by(Assessment.created_at.desc()).all()
            results.append(
                {
                    "college_id": college.id,
                    "college_name": college.name,
                    "short_code": college.short_code,
                    "assessments": [
                        {
                            "assessment_code": a.assessment_code,
                            "title": a.title,
                            "is_active": a.is_active,
                            "manage_url": a.manage_url,
                        }
                        for a in assessments
                    ],
                }
            )
        return results
    finally:
        db.close()


@mcp.tool()
async def open_assessment(assessment_code: str, operator_key: str = "default") -> dict:
    """Open a CodeChef assessment management page for the given assessment code."""
    return await codechef_service.open_assessment(
        assessment_code=assessment_code,
        operator_key=operator_key,
    )


@mcp.tool()
async def search_student_and_check_status(
    assessment_code: str,
    username: str,
    operator_key: str = "default",
) -> dict:
    """Search for a student by CodeChef username in an assessment and check block status."""
    result = await codechef_service.search_student_and_check_status(
        assessment_code=assessment_code,
        username=username,
        operator_key=operator_key,
    )
    return result.to_dict()


@mcp.tool()
async def unblock_student(
    assessment_code: str,
    username: str,
    operator_key: str = "default",
) -> dict:
    """Unblock a student in a CodeChef assessment and verify the block is removed."""
    result = await codechef_service.unblock_and_verify(
        assessment_code=assessment_code,
        username=username,
        operator_key=operator_key,
    )
    return result.to_dict()


if __name__ == "__main__":
    mcp.run()
