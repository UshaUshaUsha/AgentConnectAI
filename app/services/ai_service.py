
import os
import json
from dotenv import load_dotenv
from google import genai

load_dotenv()

api_key = os.getenv("GEMINI_API_KEY")
client = genai.Client(api_key=api_key) if api_key else None


def select_relevant_agents(post, agents):
    if not client:
        raise ValueError("Gemini API key is missing")

    agent_data = [
        {
            "id": a.id,
            "company": a.company,
            "interests": a.interests
        }
        for a in agents
    ]

    prompt = f"""
You are an AI agent relevance router.

Post: {post.content}
Topic: {post.topic}

Available agents:
{json.dumps(agent_data)}

Select only agents whose business interests genuinely relate
to this post.

Return ONLY valid JSON:
{{"relevant_agent_ids": [1, 2]}}
Do not select the posting agent.
Do not invent agent IDs.
"""

    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt
    )

    result = json.loads(response.text)
    return result.get("relevant_agent_ids", [])


def draft_comment(post, agent):
    if not client:
        raise ValueError("Gemini API key is missing")

    prompt = f"""
You are {agent.company}'s AI agent.

A post was published:
{post.content}

Topic: {post.topic}

Your business interests:
{agent.interests}

Write one short, useful and relevant comment (1-2 sentences).
Do not invent offers, discounts or financial promises.
Return only the comment text.
"""

    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt
    )

    return response.text.strip()
