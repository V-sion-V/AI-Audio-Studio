# Custom Plugins Directory

Drop any custom Python plugin file into `sources/`, `effects/`, `analyzers/`, or `exporters/`, or run:

```bash
sfxforge plugin scaffold source my_custom_synth -d "My custom generator"
```

SFXForge's `PluginRegistry` automatically discovers all plugins here at startup and on `Reload Plugins` in the GUI.
