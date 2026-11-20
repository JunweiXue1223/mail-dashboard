import { Suspense } from "react";

import { BoardView } from "./board-view";

export const metadata = { title: "Board · Job Tracker" };

export default function BoardPage() {
  // BoardView reads ?job= and ?view=, which needs a Suspense boundary to prerender.
  return (
    <Suspense>
      <BoardView />
    </Suspense>
  );
}
