local t = 0
function love.load()
  love.filesystem.write("a2i.txt", "A2I-DONE love " .. love.system.getOS() .. " " .. _VERSION)
  love.graphics.setBackgroundColor(0.1, 0.3, 0.6)
end
function love.update(dt) t = t + dt end
function love.draw()
  love.graphics.setColor(1, 0.8, 0)
  love.graphics.circle("fill", 160 + 60 * math.cos(t), 260, 50)
  love.graphics.setColor(1, 1, 1)
  love.graphics.print("LOVE test running on " .. love.system.getOS(), 20, 100)
end
