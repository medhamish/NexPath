#  NexPath – AI-Driven Career Guidance & Skill Development Platform

**NexPath** is a career development platform designed to bridge the gap between academic learning and industry requirements. It helps students and aspiring professionals identify their skill gaps, explore career opportunities, build personalized learning roadmaps, and prepare for technical interviews.

The platform focuses on aligning individual skills with industry expectations and providing a structured path toward career readiness.

## 🌐 Live Demo

**[Visit NexPath](https://nexpath-hxei.onrender.com/)**

## ✨ Key Features

- **User Authentication:** Create an account and maintain a personalized career profile.
- **Resume Analysis:** Upload resumes in PDF, DOCX, or TXT format to extract and analyze skills and experience.
- **Skill Gap Analysis:** Compare existing skills against the requirements of a selected career role.
- **Career Recommendations:** Explore relevant career paths based on your skills and interests.
- **Personalized Learning Roadmaps:** Generate structured learning plans with timelines, milestones, and actionable steps.
- **Progress Tracking:** Track completed roadmap activities and monitor learning progress.
- **AI Career Mentor:** Get contextual career guidance through an interactive mentor (when the optional AI service is enabled).
- **AI Mock Interviews:** Practice interview questions and receive structured feedback on your answers.
- **Voice-Based Interaction:** Support for speech input and spoken interviewer responses when the local speech services are enabled.
- **Persistent Workspace:** Save your profile, roadmap, and learning progress across sessions.

## 🛠️ Technology Stack

| Component | Technology |
|---|---|
| Frontend | HTML5, CSS3, JavaScript |
| Backend | Python, FastAPI |
| Database | PostgreSQL |
| API Communication | REST API |
| Resume Processing | PDF, DOCX and TXT parsing |
| AI Integration | Ollama (optional local model) |
| Speech Processing | Whisper and Piper (optional) |
| Containerization | Docker, Docker Compose |
| Deployment | Render |

## 🏗️ System Architecture

NexPath follows a client-server architecture.

1. **Frontend Layer:** Provides the user interface for authentication, resume uploads, career exploration, roadmaps, and interview practice.
2. **Backend Layer:** FastAPI handles authentication, resume processing, skill matching, roadmap generation, and application logic.
3. **Database Layer:** PostgreSQL stores user profiles, application state, learning roadmaps, and related information.
4. **AI Layer:** Optional locally hosted language and speech models provide contextual mentoring, roadmap text generation, and mock interview interactions.

## ⚙️ Getting Started

### Prerequisites

Make sure you have the following installed:

- Python 3.11+
- Docker Desktop
- Git
- PostgreSQL (if running without Docker)

### 1. Clone the Repository

```bash
git clone https://github.com/medhamish/NexPath.git
```

### 2. Navigate to the Backend

```bash
cd NexPath/nexpath-backend
```

### 3. Configure Environment Variables

Copy the example environment file:

**Windows PowerShell:**
```powershell
Copy-Item .env.example .env
```

Configure the required database and application settings in `.env`.

### 4. Run Using Docker

```bash
docker compose up --build
```

This starts the application stack.

### 5. Access the Application

| Service | URL |
|---|---|
| NexPath Frontend | http://localhost:8080 |
| FastAPI Backend | http://localhost:8000 |
| API Documentation | http://localhost:8000/docs |
| PostgreSQL | localhost:5432 |

For optional AI-powered features, refer to the backend documentation for enabling the local AI profile.

## 🔄 How NexPath Works

1. **Create Your Profile:** Register and provide your career preferences.
2. **Upload Your Resume:** Let the platform extract relevant skills and experience.
3. **Select a Career Goal:** Choose the role or domain you want to pursue.
4. **Analyze Skill Gaps:** Compare your current capabilities with industry requirements.
5. **Generate a Roadmap:** Receive a structured learning plan with timelines and milestones.
6. **Track Your Progress:** Update completed activities and monitor your development.
7. **Prepare for Interviews:** Practice through mock interviews and receive feedback.

## 🔮 Future Scope

- Integration with live job portals and internship opportunities.
- More advanced AI-powered career recommendations.
- Expanded role and industry-specific skill databases.
- Integration with professional certification platforms.
- Advanced analytics for measuring career readiness.
- Support for additional languages and voice-based interactions.

## 🎯 Project Objective

The primary objective of NexPath is to make career planning more accessible, structured, and personalized by connecting students' existing capabilities with industry expectations.

Rather than leaving learners confused about what to study next, NexPath aims to provide a clear, actionable pathway from their current skill level to their desired career.

## Developed By

**Medha Mishra**

B.Tech – Information Technology

GitHub: [@medhamish](https://github.com/medhamish)

---

*Building a clearer path from learning to earning. One skill at a time.* 🌱
