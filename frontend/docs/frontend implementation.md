# Lecture2Notes — Frontend Implementation Plan

## Goal

Build a simple, modern, local-first React + TypeScript frontend for the existing FastAPI backend.

The application has exactly **three screens**:

1. Upload Video
2. Process Video
3. Handoff Results — download `context.md` and copy `prompt.md`

Do not build a dashboard, lecture-details page, authentication, analytics, or a separate lecture history experience.

## 1. Technology

- React + Vite
- TypeScript
- Tailwind CSS
- shadcn/ui for common components
- Lucide React icons
- React Router for the three routes
- Axios for API requests
- React hooks for local state

Keep the frontend separate from the existing backend. Reuse existing FastAPI endpoints and response schemas; inspect the backend before wiring requests. Do not invent new endpoints.

## 2. Screens and User Flow

### Screen 1 — Upload Video (`/`)

- Modern drag-and-drop upload area and Browse button.
- Accept only file formats supported by the backend.
- Display selected filename, size, and validation errors.
- Support large video uploads with upload progress and clear failure handling.
- Start processing only after the upload succeeds.
- Navigate to the processing screen using the actual job/video ID returned by the backend.

### Screen 2 — Process Video (`/process/:videoId`)

- Show the uploaded video name and current processing status.
- Display backend processing stages in a clean vertical stepper when the API exposes stage information.
- Reflect real backend status only; do not fabricate percentages or mark stages complete without backend evidence.
- Poll the existing job/status endpoint at a reasonable interval.
- Handle running, completed, failed, and interrupted states.
- Show a useful error message if processing fails.
- When processing and handoff generation are complete, navigate to the results screen.

If the backend does not expose detailed stage progress, show a simple processing indicator and the current overall status instead.

### Screen 3 — Handoff Results (`/results/:videoId`)

This screen has only two deliverables:

**A. `context.md`**
- Show the filename and a Download button.
- Download the generated context file using the existing backend endpoint or a verified file response.
- Use the filename `context.md` for the downloaded file.

**B. `prompt.md`**
- Display the complete prompt content directly on the screen in a readable, selectable text area or code-style panel.
- Add a prominent Copy Prompt button.
- Copy the exact prompt content returned by the backend using the Clipboard API.
- Show clear success or failure feedback after the copy action.
- Do not require the user to open or download the prompt file to copy it.

Do not add a lecture-details page, extra tabs, image gallery, editor, or unrelated actions.

## 3. Navigation and State

Keep navigation simple:

`Upload → Processing → Handoff Results`

- Pass the actual `videoId`/job ID returned by the backend through routes.
- Keep only the state needed for the current workflow.
- On page refresh, use the route ID to reload status or handoff content from the backend.
- Do not rely only on in-memory state for processing status or generated files.
- Provide a clear way to return to Upload after results are ready.

## 4. Suggested Frontend Structure

```text
frontend/
├── src/
│   ├── components/
│   │   ├── layout/
│   │   └── common/
│   ├── pages/
│   │   ├── UploadPage.tsx
│   │   ├── ProcessingPage.tsx
│   │   └── ResultsPage.tsx
│   ├── services/
│   │   ├── api.ts
│   │   └── lectureService.ts
│   ├── hooks/
│   ├── types/
│   ├── App.tsx
│   └── main.tsx
├── .env
└── package.json
```

Keep components and abstractions small. Do not create a large folder hierarchy.

## 5. Backend Integration

Before implementation, inspect the actual FastAPI routes and schemas for:

- Video upload.
- Starting processing, if separate from upload.
- Job status and processing-stage information.
- Handoff status.
- Downloading/reading `lecture_context.md`.
- Reading `claude_prompt.md`.

Reuse the existing endpoints. If generation is not automatically triggered by the existing processing workflow, call the existing handoff generation endpoint at the appropriate point and handle its status.

Configure the API base URL through:

```env
VITE_API_BASE_URL=http://localhost:8000
```

Configure FastAPI CORS for the local Vite development origin.

## 6. Design Requirements

- Modern SaaS-style visual design.
- Clean light theme with a restrained accent color.
- Consistent spacing, typography, cards, buttons, and status indicators.
- Responsive layout, with desktop as the primary target.
- Clear loading, empty, success, and error states.
- Accessible labels and keyboard-friendly controls.
- No unnecessary animations or decorative dashboard elements.

## 7. Implementation Steps

1. **Foundation:** Set up the React/Vite project, styling, shared layout, routes, API client, and TypeScript types based on the real backend schemas.
2. **Upload and processing:** Implement video selection/upload, processing navigation, status polling, and failure handling.
3. **Handoff results:** Implement context download and prompt display/copy, then test the complete upload-to-results workflow.

## 8. Scope Restrictions

- Local deployment only; frontend at `localhost:5173`, backend at `localhost:8000` by default.
- Do not modify backend processing logic or Phases 1–10.
- Do not add authentication, Redux, a database, WebSockets, cloud storage, or a new AI integration.
- Do not add dashboard, lecture history, or lecture-details screens.
- Do not add a built-in Markdown editor.
- Do not change the backend API just to fit the frontend; report any genuine API gap before proposing the smallest necessary backend change.

## 9. Acceptance Criteria

- User can select and upload a supported local video.
- Large uploads show progress and recover gracefully from errors.
- Processing screen displays actual backend status.
- Refreshing the processing route can recover the job status using its ID.
- Completed processing leads to the results screen.
- `context.md` downloads successfully with the expected filename.
- Full `prompt.md` content is visible on the results screen.
- Copy Prompt copies the exact prompt content and provides feedback.
- Failed processing displays a useful error and does not show false success.
- The complete workflow works against the existing local FastAPI backend.
