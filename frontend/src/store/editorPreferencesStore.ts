// Code viewer preferences. Loaded from the server after sign-in, saved there from Settings.
import { create } from "zustand";
import { persist } from "zustand/middleware";

interface EditorPreferencesState {
  fontSize: number;
  wordWrap: boolean;
  defaultRepairIterations: number;
  setEditor: (patch: Partial<Pick<EditorPreferencesState, "fontSize" | "wordWrap" | "defaultRepairIterations">>) => void;
}

export const useEditorPreferencesStore = create<EditorPreferencesState>()(
  persist(
    (set) => ({
      fontSize: 13,
      wordWrap: false,
      defaultRepairIterations: 3,
      setEditor: (patch) => set(patch),
    }),
    { name: "migration2-editor" }
  )
);
