local function render(label)
    local recording = label ~= nil and label ~= "" and label ~= "idle"
    barWidget.setVisible(recording)
    if recording then
        barWidget.setText(label)
        barWidget.setTooltip("Lecture recording · click to mark this moment")
    end
end

noctalia.state.watch("recording", render)
render(noctalia.state.get("recording"))

function onClick()
    noctalia.runAsync({noctalia.expandPath("~/.local/bin/lecture-asides-control"), "mark"})
end
