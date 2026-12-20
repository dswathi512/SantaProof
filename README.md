# SantaProof 🎅
### Privacy-First Secret Santa with Purchase-Aware Recovery

**SantaProof** is a privacy-focused Secret Santa platform designed to make gift exchanges more reliable when unexpected dropouts happen.

Traditional Secret Santa platforms focus mainly on generating assignments. But what happens when someone drops out after participants have already started shopping?

A replacement assignment is not always straightforward. Someone may have already purchased a gift, certain participants may have restrictions against gifting one another, and revealing assignment information could compromise the surprise.

**SantaProof addresses this problem through privacy-preserving, purchase-aware recovery.** It helps organizers manage disruptions while considering participants' purchase commitments, respecting gift restrictions, and keeping sensitive assignment information private.

---

## 1. The Problem

Secret Santa is meant to be fun, but managing an exchange becomes complicated when participants drop out.

Consider this situation:

- A group of friends creates a Secret Santa exchange.
- Each participant receives a secret gift recipient.
- Some participants begin purchasing their gifts.
- One participant unexpectedly drops out.

A normal redraw can create several problems:

1. **Purchase disruption:** Someone may have already purchased a gift for their assigned recipient.
2. **Restriction conflicts:** A replacement assignment must not violate gift restrictions.
3. **Privacy risks:** Revealing the complete assignment list to the organizer could expose everyone's secret recipient.
4. **Manual coordination:** Organizers may have to investigate the situation and manually rearrange assignments.

SantaProof is designed to handle these challenges without sacrificing the privacy and surprise that make Secret Santa special.

## 2. Our Solution

SantaProof introduces a **privacy-first, purchase-aware recovery workflow**.

Instead of treating every dropout as a reason to simply redraw assignments, the platform considers the state of the exchange before proposing a recovery.

The recovery process takes into account:

- **Purchase commitments:** Whether participants have indicated that they have purchased or committed to their gifts.
- **Gift restrictions:** Participant-defined restrictions that must be respected when considering replacement assignments.
- **Assignment validity:** Whether a proposed recovery maintains a valid assignment structure.
- **Privacy and inference risk:** Whether the recovery could expose sensitive assignment information or allow someone to infer another participant's recipient.

When recovery is required, the system evaluates the available information and presents an appropriate proposal for organizer review.

The organizer can review and approve or reject the proposed recovery without gaining access to the complete Secret Santa assignment mapping.

**The goal is simple: recover the exchange while minimizing disruption, respecting purchase commitments, and protecting participant privacy.**

## 3. Key Features

### 3.1 Privacy-First Secret Santa

Privacy is a core design principle, not an optional feature.

- Participants can view their own assigned recipient.
- Participants cannot view other participants' assignments.
- The organizer cannot access the complete assignment mapping.
- The organizer can manage the exchange without being given everyone's secret recipient.
- Recovery notifications and organizer-facing information must not expose old or new recipient mappings.

Even when the organizer participates in the exchange, their own assignment is treated like any other participant's assignment.

### 3.2 Purchase-Aware Recovery

This is one of SantaProof's central features.

A participant dropping out after gifts have been purchased creates a different problem from someone dropping out immediately after joining.

SantaProof considers purchase and gift-status information during recovery so that the system can account for commitments already made.

The recovery workflow is designed to:

1. Identify the dropout and the affected exchange.
2. Evaluate relevant participant and assignment information.
3. Consider purchase commitments and gift restrictions.
4. Evaluate whether a valid recovery can be proposed.
5. Present the proposal for organizer approval.
6. Apply an approved recovery while preserving assignment privacy.

This is not a payment, refund, or physical gift-transfer system. It uses purchase-status information to make better assignment-recovery decisions.

### 3.3 Private Gift Restrictions

Participants may have people they should not be assigned to, such as family members, partners, or people they have already exchanged gifts with.

SantaProof allows participants to manage their own restrictions.

- Participants can create, view, and delete their own restrictions.
- A participant can select a restriction target by username.
- The backend resolves and validates the selected participant.
- No participant can inspect another participant's restriction targets.
- The organizer may know that restrictions exist in aggregate, but cannot see who restricted whom.

Restrictions are enforced by the backend rather than being trusted to frontend validation alone.

### 3.4 Flexible Exchange Creation

SantaProof supports two organizer modes:

**Organize Only**

The organizer manages the exchange but does not participate in the draw.

**Organize and Participate**

The organizer manages the exchange and also receives their own secret recipient, just like other participants.

In both modes, the organizer does not receive access to the complete assignment mapping.

### 3.5 Secret Assignment Generation

SantaProof generates Secret Santa assignments while respecting the exchange's restrictions.

The assignment process is designed to ensure:

- Participants are assigned valid recipients.
- A participant is not assigned to themselves.
- Gift restrictions are respected.
- Assignment information remains private.
- The organizer does not receive a complete mapping of the draw.

### 3.6 Wishlists and Gift Statuses

Participants can maintain wishlists to give their Secret Santa useful gift ideas.

Gift-status information also helps the platform understand the progress of the exchange and make more informed recovery decisions.

### 3.7 Recovery Approval

Recovery is not silently imposed on the exchange.

When a recovery proposal requires organizer review:

1. The organizer is informed that a decision is required.
2. The organizer reviews the proposal.
3. The organizer approves or rejects it.
4. The backend processes the permitted action.
5. The exchange's assignment state is updated according to the recovery result.

The organizer is given the information needed to make a decision without being shown private assignment mappings.

### 3.8 Notifications

SantaProof defines notification events for important exchange activities, including:

- Initial draw completion.
- Recovery proposals requiring organizer review.
- Recovery-related assignment changes.
- Recovery outcomes.

Email delivery is optional and depends on configuring an email provider such as Amazon SES. The local demonstration environment does not represent live email delivery.

---

## 4. How Purchase-Aware Recovery Works

Consider an example:

A Secret Santa exchange has several participants. Everyone has received an assignment, and some participants have already started purchasing gifts.

One participant unexpectedly drops out.

A simple redraw could disrupt existing gift commitments or introduce restriction conflicts.

SantaProof approaches the situation differently.

```mermaid
flowchart TD
    A["Participant drops out"] --> B["Identify affected exchange"]
    B --> C["Evaluate exchange and assignment state"]
    C --> D["Consider purchase commitments"]
    D --> E["Validate gift restrictions"]
    E --> F["Evaluate privacy and assignment validity"]
    F --> G["Generate recovery proposal"]
    G --> H["Organizer reviews proposal"]
    H --> I{"Approved?"}
    I -->|Yes| J["Apply permitted recovery"]
    I -->|No| K["Keep existing state"]
    J --> L["Update affected assignment state"]
    L --> M["Notify affected participants"]
```

The recovery process is designed to balance three important requirements:

| Requirement | How SantaProof addresses it |
|---|---|
| Purchase commitments | Considers participants' gift and purchase statuses. |
| Restriction compliance | Validates proposed assignments against restrictions. |
| Privacy | Avoids exposing the complete assignment mapping to the organizer. |

The recovery engine is intended to minimize unnecessary disruption while preserving the integrity of the exchange.

---

## 5. Privacy and Security Architecture

Privacy is built into the way SantaProof handles data and permissions.

### Participant privacy

Each participant should only be able to access information belonging to them or information explicitly intended for them.

### Organizer privacy boundaries

The organizer can manage the exchange, review recovery proposals, and perform authorized administrative actions.

However, the organizer must not be able to retrieve the full assignment mapping, even when participating in the draw.

### Restriction privacy

Restriction targets are private to the participant who created them. The organizer only receives aggregate information about the existence of restrictions where needed.

### Backend authorization

Sensitive operations are validated by the backend. Frontend visibility is not treated as a security boundary.

### Encryption and authentication

SantaProof uses Amazon Cognito for authentication and AWS Key Management Service (KMS) for encryption-related key management.

---

## 6. System Architecture

SantaProof uses a serverless AWS backend with a React-based frontend.

### Architecture overview

```mermaid
flowchart TB
    U["Participants and Organizer"]
    FE["React + TypeScript Frontend"]
    AUTH["Amazon Cognito"]
    API["Amazon API Gateway"]
    L["AWS Lambda - Python"]
    S["Application Services"]
    R["Recovery and Assignment Logic"]
    D[("Amazon DynamoDB")]
    K["AWS KMS"]

    U --> FE
    FE <--> AUTH
    FE --> API
    API --> L
    L --> S
    S --> R
    S <--> D
    L --> K
```

### Technology stack

| Layer | Technology | Responsibility |
|---|---|---|
| Frontend | React, TypeScript | User interface and exchange workflows |
| API layer | Amazon API Gateway | Receives and routes application requests |
| Backend | Python, AWS Lambda | Executes application logic and API operations |
| Database | Amazon DynamoDB | Stores exchange and participant data |
| Authentication | Amazon Cognito | User authentication and identity management |
| Encryption | AWS KMS | Encryption key management |
| Development | Git, GitHub | Version control and collaboration |

### How the components work together

**1. Frontend — React and TypeScript**

Provides the interface for organizers and participants to create exchanges, join exchanges, manage restrictions, view assignments, maintain wishlists, and interact with recovery workflows.

**2. API Gateway**

Provides the HTTP API entry point between the frontend and backend.

**3. AWS Lambda — Python**

Runs the backend application logic, including exchange management, authorization, assignment operations, and recovery workflows.

**4. Application Services**

Contain the business rules for exchanges, participants, restrictions, assignments, purchase statuses, and recovery decisions.

**5. Amazon DynamoDB**

Persists the application's data, including exchange and participant information.

**6. Amazon Cognito**

Provides authentication and identity management so that backend operations can be associated with authenticated users.

**7. AWS KMS**

Supports encryption key management for protecting sensitive application data.

This architecture keeps the backend serverless and separates the frontend, API, business logic, persistence, authentication, and encryption responsibilities.

---

## 7. Technology Stack

- **Languages:** Python, TypeScript, JavaScript
- **Frontend:** React
- **Backend:** Python, AWS Lambda
- **API:** Amazon API Gateway
- **Database:** Amazon DynamoDB
- **Authentication:** Amazon Cognito
- **Encryption:** AWS KMS
- **Version Control:** Git and GitHub

---

## 8. Getting Started

### Prerequisites

Ensure the following tools are installed:

- Node.js (LTS)
- npm
- Python 3.11+
- AWS CLI
- Git

### Step 1: Clone the Repository

```bash
git clone <YOUR_REPOSITORY_URL>
cd SantaProof
```

### Step 2: Configure the Frontend

Navigate to the frontend directory:

```bash
cd frontend
npm install
```

Create a `.env.local` file inside the `frontend` directory:

```env
VITE_AWS_REGION=your-aws-region
VITE_COGNITO_USER_POOL_ID=your-cognito-user-pool-id
VITE_COGNITO_CLIENT_ID=your-cognito-app-client-id
VITE_API_BASE_URL=your-api-gateway-url
VITE_DEMO_MODE=0
```

Replace the values with the configuration from your AWS deployment.

These variables configure:

- **AWS Region:** The region hosting the application resources.
- **Cognito User Pool ID:** Identifies the authentication user pool.
- **Cognito Client ID:** Identifies the frontend application client.
- **API Base URL:** Points the frontend to the deployed API Gateway endpoint.
- **Demo Mode:** Disabled for the AWS-backed application.

### Step 3: Start the Frontend

Run:

```bash
npm run dev
```

Vite starts the frontend development server. Open the URL displayed in the terminal, typically:

```text
http://localhost:5173
```

### Step 4: Backend and AWS Infrastructure

SantaProof uses a serverless AWS backend.

The backend infrastructure consists of:

- Amazon API Gateway for HTTP API routing.
- AWS Lambda for Python backend execution.
- Amazon DynamoDB for persistent application data.
- Amazon Cognito for authentication and identity management.
- AWS KMS for encryption key management.

The frontend communicates with the deployed backend through API Gateway.

For independent deployment, configure AWS credentials using the AWS CLI, review the CloudFormation infrastructure templates in the repository, and deploy the required resources to your AWS account. Configure the frontend environment variables using the resulting resource identifiers.

### Step 5: Explore SantaProof

Once the frontend is running and connected to the backend, users can explore the application workflows:

- Create and manage Secret Santa exchanges.
- Join an exchange using its invitation details.
- Generate secret assignments.
- Manage private gift restrictions.
- Add wishlist items and update gift statuses.
- Handle participant dropouts through purchase-aware recovery.
- Review and approve recovery proposals as an organizer.

The application enforces participant-level access controls and protects confidential assignment information throughout these workflows.
## 9. Testing

Run the backend test suite from the backend directory:

```bash
pytest
```

The tests cover backend behavior and application rules, including exchange operations, restrictions, assignments, authorization, and recovery-related logic.

---

## 10. What Makes SantaProof Different?

Most Secret Santa applications focus on one main task: generating a random assignment.

SantaProof focuses on what happens **after the draw**, when real-world situations make the exchange difficult to manage.

| Traditional Secret Santa workflow | SantaProof |
|---|---|
| Generates assignments | Generates and manages assignments |
| Redraws may disrupt existing commitments | Considers purchase and gift statuses during recovery |
| Restrictions may be handled manually | Enforces private gift restrictions |
| Organizers may need assignment visibility | Protects the complete assignment mapping |
| Dropouts require manual coordination | Provides an organizer-reviewed recovery workflow |
| Privacy is often secondary | Privacy is a core architectural requirement |

### Our key differentiators

1. **Purchase-aware recovery:** Recovery decisions consider existing gift and purchase commitments.
2. **Privacy-preserving design:** Organizers manage exchanges without accessing the complete assignment mapping.
3. **Private restrictions:** Participants control their own gift restrictions.
4. **Controlled recovery:** Recovery proposals go through an organizer review process.
5. **Serverless architecture:** AWS services provide a scalable foundation for backend operations.

---

## 11. Future Improvements

Potential improvements include:

- More advanced recovery optimization.
- Additional purchase-status and gift-progress options.
- Expanded notification delivery through Amazon SES.
- Production frontend hosting and deployment automation.
- More recovery analytics while preserving participant privacy.
- Additional security and privacy testing.

---

## 12. Project Vision

SantaProof aims to make Secret Santa more dependable without taking away its most important part: the surprise.

By combining purchase-aware recovery, private gift restrictions, controlled organizer approval, and privacy-focused architecture, SantaProof helps groups handle unexpected changes while keeping everyone's assignments confidential.

**SantaProof — Keep the surprise. Protect the privacy. Recover the exchange.**
