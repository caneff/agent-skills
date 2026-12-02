// Fixture for error-handling's JavaScript pass: key in answer-key.md.

try { load(); } catch {}

try { load(); } catch (e) {}

try {
  load();
} catch (e) {
  // the file may be absent
}

load().catch(() => {});
load().catch(() => undefined);
load().catch(function () { return null; });

try { load(); } catch (e) { console.log(e); }

try { load(); } catch (e) { console.debug("load", e); }

try { load(); } catch (e) { throw new Error("load failed", { cause: e }); }

try { load(); } catch (e) { handle(e); }

try { load(); } catch (e) { console.error(e); }

try { load(); } catch (e) { console.log(e); handle(e); }

load().catch((e) => handle(e));
load().catch(() => 0);
load().catch(() => { return fallback; });

// eslint-disable-next-line no-empty -- storage is optional in private mode
try { save(); } catch {}

try { save(); } catch {} // eslint-disable-line no-restricted-syntax -- best-effort save

// eslint-disable-next-line no-empty
try { save(); } catch {}

// eslint-disable-next-line no-console -- not about this silence
try { save(); } catch {}
