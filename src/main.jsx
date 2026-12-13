import React, { useEffect, useRef } from 'react'
import { createRoot } from 'react-dom/client'
import { App } from './app.jsx'
import './styles.css'

function CustomCursor() {
  const cursor = useRef(null)

  useEffect(() => {
    const motion = matchMedia('(pointer: fine) and (prefers-reduced-motion: no-preference)')
    const dot = cursor.current
    let frame = 0
    let x = 0
    let y = 0
    let targetX = 0
    let targetY = 0
    let visible = false

    function render() {
      x += (targetX - x) * 0.2
      y += (targetY - y) * 0.2
      dot.style.transform = `translate3d(${x}px, ${y}px, 0)`
      frame = visible ? requestAnimationFrame(render) : 0
    }

    function hide() {
      visible = false
      dot.classList.remove('cursor-visible', 'cursor-expanded')
      cancelAnimationFrame(frame)
      frame = 0
    }

    function move(event) {
      if (!motion.matches || event.pointerType !== 'mouse') return
      targetX = event.clientX
      targetY = event.clientY
      if (!visible) {
        visible = true
        x = targetX
        y = targetY
        dot.classList.add('cursor-visible')
        render()
      }
      dot.classList.toggle('cursor-expanded', Boolean(event.target.closest('a, button')))
    }

    window.addEventListener('pointermove', move)
    window.addEventListener('blur', hide)
    document.documentElement.addEventListener('pointerleave', hide)
    motion.addEventListener('change', hide)
    return () => {
      hide()
      window.removeEventListener('pointermove', move)
      window.removeEventListener('blur', hide)
      document.documentElement.removeEventListener('pointerleave', hide)
      motion.removeEventListener('change', hide)
    }
  }, [])

  return <div ref={cursor} className="custom-cursor" aria-hidden="true"><span /></div>
}

createRoot(document.getElementById('root')).render(<App Cursor={CustomCursor} />)
