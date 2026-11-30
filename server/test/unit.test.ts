import { describe, expect, it } from "vitest";
import {
  normalizeText,
  resolveExerciseMuscleGroup,
  secondaryMuscleGroups,
} from "../src/catalog/reference";
import { dateKeyInTimeZone, shiftDateKey, startOfWeekKey } from "../src/lib/time";
import { mergeNotes } from "../src/services/sync";

const base = {
  name: "",
  name_ru: "",
  category: "upper legs",
  target: "glutes",
  muscle_group: "glutes",
  secondary_muscles: [],
};

describe("muscle group resolver (port of src/lib/muscles.ts)", () => {
  it("maps upper legs + quads target to quads", () => {
    expect(
      resolveExerciseMuscleGroup({
        ...base,
        name: "leg extension",
        name_ru: "Разгибание ног",
        target: "quads",
      }),
    ).toBe("quads");
  });

  it("uses the exercise name for squats even when target is glutes", () => {
    expect(
      resolveExerciseMuscleGroup({
        ...base,
        name: "barbell full squat",
        name_ru: "Приседания со штангой",
        target: "glutes",
      }),
    ).toBe("quads");
  });

  it("maps upper arms + biceps to biceps", () => {
    expect(
      resolveExerciseMuscleGroup({
        ...base,
        category: "upper arms",
        name: "barbell curl",
        name_ru: "Подъём штанги на бицепс",
        target: "biceps",
      }),
    ).toBe("biceps");
  });

  it("maps waist to core", () => {
    expect(
      resolveExerciseMuscleGroup({
        ...base,
        category: "waist",
        name: "3/4 sit-up",
        name_ru: "Скручивания 3/4",
        target: "abs",
      }),
    ).toBe("core");
  });

  it("adds secondary groups and keeps the original target when the primary was refined", () => {
    const groups = secondaryMuscleGroups(
      { target: "glutes", secondary_muscles: ["quads", "hamstrings"] },
      "quads",
    );
    expect(groups.sort()).toEqual(["glutes", "hamstrings"]);
  });
});

describe("normalization", () => {
  it("lowercases, replaces ё and strips punctuation", () => {
    expect(normalizeText("  ЖИМ  Штанги — лёжа!  ")).toBe("жим штанги лежа");
  });
});

describe("dates and timezones", () => {
  it("resolves different local dates for one instant", () => {
    const instant = Date.UTC(2026, 0, 1, 12, 0, 0);
    expect(dateKeyInTimeZone("Pacific/Kiritimati", instant)).toBe("2026-01-02");
    expect(dateKeyInTimeZone("America/Los_Angeles", instant)).toBe("2026-01-01");
  });

  it("shifts and computes Monday week starts", () => {
    expect(shiftDateKey("2026-12-01", -1)).toBe("2026-11-30");
    expect(startOfWeekKey("2026-12-01")).toBe("2026-11-30");
    expect(startOfWeekKey("2026-11-30")).toBe("2026-11-30");
  });
});

describe("sync note merge", () => {
  it("keeps the only non-empty note", () => {
    expect(mergeNotes("", "new")).toBe("new");
    expect(mergeNotes("old", "")).toBe("old");
  });

  it("keeps the longer note when one contains the other", () => {
    expect(mergeNotes("bench 80", "bench 80 x5")).toBe("bench 80 x5");
  });
  it("concatenates different notes", () => {
    expect(mergeNotes("a", "b")).toBe("a\n\n---\n\nb");
  });
});
