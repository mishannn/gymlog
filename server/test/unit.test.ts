import { describe, expect, it } from "vitest";
import {
  normalizeText,
  resolveExerciseMuscleGroup,
  secondaryMuscleGroups,
} from "../src/catalog/reference";
import { dateKeyInTimeZone, shiftDateKey, startOfWeekKey } from "../src/lib/time";
import { mergeNotes } from "../src/services/sync";
import { fetchClientMetadataResource, isPrivateHostname } from "../src/oauth-network";
import { HomePage, RegisterPage, SignInPage } from "../src/views/pages";
import { appHomeUrl } from "../src/env";
import { detectLocale, resolveLocale } from "../src/i18n";
import { safeNext } from "../src/lib/forms";
import { PENDING_APPROVAL_REASON, userState } from "../src/lib/approval";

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

describe("private hostname guard", () => {
  it("rejects loopback, private ranges and every IPv6 literal", () => {
    for (const host of [
      "localhost",
      "app.local",
      "127.0.0.1",
      "10.1.2.3",
      "192.168.1.1",
      "172.20.1.1",
      "169.254.169.254",
      "100.64.0.1",
      "0.0.0.0",
      "224.0.0.1",
      "[::1]",
      "[::ffff:127.0.0.1]",
      "[fe80::1]",
      "[fd00::1]",
    ]) {
      expect(isPrivateHostname(host)).toBe(true);
    }
    for (const host of ["example.com", "opencode.ai", "8.8.8.8"]) {
      expect(isPrivateHostname(host)).toBe(false);
    }
  });
});

describe("CIMD metadata transport", () => {
  it("uses manual redirects and refuses a 3xx response", async () => {
    const original = globalThis.fetch;
    const seen: Array<RequestInit | undefined> = [];
    try {
      globalThis.fetch = (async (_input: RequestInfo | URL, init?: RequestInit) => {
        seen.push(init);
        return new Response("{}", { status: 200, headers: { "content-type": "application/json" } });
      }) as typeof fetch;
      const ok = await fetchClientMetadataResource("https://example.com/client.json", {});
      expect(ok.status).toBe(200);
      expect(seen[0]?.redirect).toBe("manual");

      globalThis.fetch = (async () => new Response(null, { status: 302, headers: { location: "https://evil.example" } })) as typeof fetch;
      await expect(fetchClientMetadataResource("https://example.com/client.json", {})).rejects.toThrow(/redirect/);
    } finally {
      globalThis.fetch = original;
    }
  });
});

describe("auth pages", () => {
  it("escapes every interpolated value", () => {
    const html = String(
      SignInPage({
        csrf: `"><script>alert(1)</script>`,
        error: `<img src=x onerror="alert(1)">`,
        locale: "en",
      }),
    );
    expect(html).not.toContain("<script>alert");
    expect(html).not.toContain("<img src=x");
    expect(html).toContain("&lt;script&gt;");
    expect(html).toContain("&lt;img src=x");
  });

  it("links to the app from the fallback home page", () => {
    const homeUrl = "https://mishannn.github.io/gymlog/";
    const html = String(HomePage({ locale: "en", homeUrl }));

    expect(html).toContain(`href="${homeUrl}"`);
    expect(html).toContain("Open Gymlog");
  });

  it("links to the app from the sign-in page when a home URL is configured", () => {
    const homeUrl = "https://mishannn.github.io/gymlog/";
    const en = String(SignInPage({ csrf: "csrf", locale: "en", homeUrl }));
    const ru = String(SignInPage({ csrf: "csrf", locale: "ru", homeUrl }));

    expect(en).toContain(`href="${homeUrl}"`);
    expect(en).toContain("Open Gymlog");
    expect(ru).toContain(`href="${homeUrl}"`);
    expect(ru).toContain("Открыть Gymlog");

    const register = String(RegisterPage({ csrf: "csrf", locale: "en", homeUrl }));
    expect(register).toContain(`href="${homeUrl}"`);
    expect(register).toContain("Open Gymlog");
  });

  it("localizes the hero and footer on both auth pages", () => {
    const ru = String(SignInPage({ csrf: "csrf", locale: "ru" }));
    const en = String(SignInPage({ csrf: "csrf", locale: "en" }));

    expect(ru).toContain("Дневник тренировок");
    expect(ru).toContain("Тренируйся.");
    expect(ru).toContain("Записывай.");
    expect(ru).toContain("Прогрессируй.");
    expect(ru).toContain("Записывайте каждый подход");
    expect(ru).toContain("Синхронизация и MCP");
    expect(ru).toContain("Gymlog · дневник тренировок");
    expect(ru).not.toContain("Workout diary");
    expect(ru).not.toContain("Train.");
    expect(ru).not.toContain("Log every set");

    expect(en).toContain("Workout diary");
    expect(en).toContain("Train.");
    expect(en).toContain("Track.");
    expect(en).toContain("Progress.");
    expect(en).toContain("Log every set");
    expect(en).toContain("Gymlog sync");
    expect(en).toContain("Gymlog · workout diary");
    expect(en).not.toContain("Дневник тренировок");
    expect(en).not.toContain("Тренируйся.");
  });
});

describe("locale detection", () => {
  it("follows Accept-Language quality and falls back to English", () => {
    expect(detectLocale("ru-RU,ru;q=0.9,en;q=0.8")).toBe("ru");
    expect(detectLocale("en-US,en;q=0.9,ru;q=0.8")).toBe("en");
    expect(detectLocale("de-DE,de;q=0.9,ru;q=0.4")).toBe("ru");
    expect(detectLocale("de-DE,de;q=0.9")).toBe("en");
    expect(detectLocale("ru;q=0,en;q=0.5")).toBe("en");
    expect(detectLocale()).toBe("en");
  });

  it("prefers explicit lang, then the cookie, then the browser", () => {
    expect(
      resolveLocale({
        explicit: "en",
        cookie: "ru",
        acceptLanguage: "ru-RU",
      }),
    ).toBe("en");
    expect(
      resolveLocale({
        cookie: "ru",
        acceptLanguage: "en-US",
      }),
    ).toBe("ru");
    expect(
      resolveLocale({
        explicit: "de",
        cookie: "de",
        acceptLanguage: "ru-RU",
      }),
    ).toBe("ru");
    expect(resolveLocale({ explicit: "ru", cookie: null, acceptLanguage: null })).toBe("ru");
  });
});

describe("post-login redirects", () => {
  it("prefers APP_HOME_URL and falls back to APP_ORIGIN", () => {
    expect(
      appHomeUrl({
        APP_HOME_URL: "https://mishannn.github.io/gymlog/",
        APP_ORIGIN: "https://mishannn.github.io",
      }),
    ).toBe("https://mishannn.github.io/gymlog/");
    expect(appHomeUrl({ APP_ORIGIN: "http://localhost:5173" })).toBe(
      "http://localhost:5173",
    );
    expect(appHomeUrl({ APP_HOME_URL: "  " })).toBeNull();
    expect(appHomeUrl({})).toBeNull();
  });

  it("accepts only local paths", () => {
    expect(safeNext("/admin/panel")).toBe("/admin/panel");
    expect(safeNext("/admin/panel?tab=users")).toBe("/admin/panel?tab=users");
    expect(safeNext("https://evil.example")).toBe("/");
    expect(safeNext("//evil.example/path")).toBe("/");
    expect(safeNext("/\\evil.example")).toBe("/");
    expect(safeNext("javascript:alert(1)")).toBe("/");
    expect(safeNext("/path\nSet-Cookie: x=1")).toBe("/");
    expect(safeNext(null)).toBe("/");
  });
});

describe("approval state", () => {
  it("maps pending, rejected, banned and admin accounts for the panel", () => {
    expect(userState({ approvalStatus: "pending", banned: true })).toBe("pending");
    expect(userState({ approvalStatus: "rejected", banned: true })).toBe("rejected");
    expect(
      userState({ banned: true, banReason: PENDING_APPROVAL_REASON }),
    ).toBe("pending");
    expect(userState({ approvalStatus: "approved", banned: true })).toBe("banned");
    expect(userState({ approvalStatus: "approved", banned: false, role: "admin" })).toBe("admin");
    expect(userState({ role: "user", banned: false })).toBe("approved");
  });
});
