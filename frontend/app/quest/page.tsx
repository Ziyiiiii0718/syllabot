"use client";

// The single quest (data/quest/bank.json, or the example bank). Rooms use the same board at
// /rooms/<id>, with questions generated from each sub-room's materials.
import QuestBoard from "./QuestBoard";

export default function QuestPage() {
  return <QuestBoard base="/quest" />;
}
