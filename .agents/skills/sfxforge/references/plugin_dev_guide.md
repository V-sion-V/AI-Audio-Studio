# Dynamic Plugin Extension Guide ("Everything is a Plugin")

Whenever an active sound design task needs a new synthesis algorithm, specialized DSP effect, custom QA metric, or export format, **extend SFXForge dynamically in 3 steps without modifying core engine code**:

## Step 1: Scaffold a Plugin File

```bash
sfxforge plugin scaffold source <plugin_name> -d "Short description"
# Kinds supported: source | effect | analyzer | exporter
```

This creates `plugins/<kind>s/<plugin_name>.py` and immediately registers it in `PluginRegistry`.

## Step 2: Implement Typed `ParamSpec` + Processing Logic

Every `ParamSpec` automatically generates:
- CLI parameter validation and `sfxforge plugin schema <kind> <name>` output;
- MCP tool introspection;
- Live sliders, dropdowns, checkboxes, and inputs in `sfxforge gui`!

### Rules for Custom Plugins
1. **Audio Buffer Contract**: Always return contiguous `float32` stereo `(N, 2)` arrays via `ensure_stereo(...)` at the provided `sample_rate`.
2. **Numerical Safety**: Never pass negative float rounding errors into fractional powers (`np.maximum(0.0, x) ** p`); avoid `NaN`/`Inf`; normalize internal peaks below `0.95`.
3. **Variation Support**: Read `int(params.get("_variation_index", 0))` combined with `seed` so `np.random.default_rng(...)` produces fresh organic textures per variation!
4. **Provenance**: `SourcePlugin.generate` returns `(audio, {"source": "custom:...", "license": "CC0/Original"})`.

## Step 3: Validate, Reload, and Commit

```bash
sfxforge plugin schema source <plugin_name>
pytest -q
git add plugins/
git commit -m "feat(plugin): add <plugin_name> custom plugin"
```

If `sfxforge gui` is already running, click **Reload Plugins** in the top bar — the new plugin appears immediately in the Inspector dropdowns.
