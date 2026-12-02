-- One reader serves all monitors. No microphone is opened by this process.
noctalia.state.set("recording", "idle")
noctalia.runStream('exec "$HOME/.local/bin/lecture-asides-control" recording-indicator --watch --follow-selection', function(line)
    noctalia.state.set("recording", line)
end)
