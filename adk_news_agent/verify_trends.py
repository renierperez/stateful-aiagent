import logging
import os
import sys

from dotenv import load_dotenv

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from adk_news_agent.tools import get_google_trends

logging.basicConfig(level=logging.INFO)


def test_google_trends() -> bool:
    load_dotenv()
    print("Testing get_google_trends with SerpApi...")

    if not os.environ.get("CUBA_NEWS_SERPAPI_KEY", "").strip():
        print("WARNING: CUBA_NEWS_SERPAPI_KEY not set. Test might fail.")

    try:
        result = get_google_trends(limit=5)
        print("\nResult:")
        print(result)

        if result.startswith("Error"):
            print("\n❌ Test Failed")
            return False
        print("\n✅ Test Passed")
        return True
    except Exception as e:
        print(f"\n❌ Exception: {e}")
        return False


if __name__ == "__main__":
    sys.exit(0 if test_google_trends() else 1)
