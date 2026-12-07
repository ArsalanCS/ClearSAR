import { useEffect, useState } from 'react'
import { PageId } from '../types'
import RadarSVG from '../components/ui/RadarSVG'

interface Props {
  onNavigate: (page: PageId) => void
}

export default function Landing({ onNavigate }: Props) {
  const [scrolled, setScrolled] = useState(false)

  useEffect(() => {
    // the page may scroll in the window or in a parent container
    const onScroll = (e: Event) => {
      const t = e.target as HTMLElement | Document
      const y = t instanceof HTMLElement ? t.scrollTop : window.scrollY
      setScrolled(y > 10)
    }
    document.addEventListener('scroll', onScroll, true)
    return () => document.removeEventListener('scroll', onScroll, true)
  }, [])

  return (
    <section className="page on landing-section" id="p-landing">
      {/* Landing nav */}
      <header className={`lnav${scrolled ? ' scrolled' : ''}`}>
        <a className="lnav-brand" href="#" aria-label="ClearSAR home">
          <img src="/logo-icon.png" alt="" className="lnav-icon" />
          <span className="lnav-word"><b>ClearSAR</b><small>Radar to Reality</small></span>
        </a>
        <nav className="lnav-links">
          <a href="#capability">Capability</a>
          <a href="#use-cases">Use cases</a>
          <a href="#pipeline">Pipeline</a>
          <a href="#metrics">Performance</a>
          <a href="#team">Team</a>
        </nav>
        <div className="lnav-actions">
          <button className="btn primary" onClick={() => onNavigate('upload')}>
            Launch Console →
          </button>
        </div>
      </header>

      {/* Hero */}
      <div className="landing">
        <div className="landing-left">
          <h1>
            See the ground truth.{' '}
            <em>In any weather.<br/>Any time.</em>
          </h1>
          <p>
            ClearSAR turns Synthetic Aperture Radar images into optical images and describes
            the scene, so you don&rsquo;t have to wait for clear skies.
          </p>
          <div className="actions">
            <button className="btn primary" onClick={() => onNavigate('upload')}>
              Launch Console
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M5 12h14M13 6l6 6-6 6"/>
              </svg>
            </button>
            <button className="btn" onClick={() => onNavigate('docs')}>Sample reports</button>
            <button className="btn ghost" onClick={() => onNavigate('admin')}>Model evaluation</button>
          </div>
          <div className="landing-metrics">
            <div className="m">
              <div className="v"><em>18.3</em> dB</div>
              <div className="lbl">PSNR · test</div>
            </div>
            <div className="m">
              <div className="v">0.306</div>
              <div className="lbl">SSIM</div>
            </div>
            <div className="m">
              <div className="v">~10s</div>
              <div className="lbl">image + summary</div>
            </div>
            <div className="m">
              <div className="v">1</div>
              <div className="lbl">UNet pass</div>
            </div>
          </div>
        </div>

        <div className="landing-right">
          <RadarSVG />
        </div>
      </div>

      {/* Capability */}
      <section className="cap-strip" id="capability">
        <div className="cap-strip-inner">
          <div className="cs-head">
            <h2>All-weather. All-light. Any orbit.</h2>
          </div>
          <div className="cap-cards">
            <div className="cap">
              <div className="lbl hi">Translate</div>
              <h3>SAR → Optical</h3>
              <p>Turns a radar image into an optical image in a single model pass.</p>
            </div>
            <div className="cap">
              <div className="lbl hi">Describe</div>
              <h3>Scene summaries</h3>
              <p>Writes a short summary of the scene, with a confidence level for each claim.</p>
            </div>
            <div className="cap">
              <div className="lbl hi">Measure</div>
              <h3>Quantified quality</h3>
              <p>PSNR, SSIM and LPIPS for every result, plus full evaluation on a test set.</p>
            </div>
            <div className="cap">
              <div className="lbl hi">Deploy</div>
              <h3>Reports</h3>
              <p>Download a PDF report with both images and the description.</p>
            </div>
          </div>
        </div>
      </section>

      {/* Use cases */}
      <section className="cap-strip alt" id="use-cases">
        <div className="cap-strip-inner">
          <div className="cs-head">
            <h2>Designed for decisions that can&rsquo;t wait for clear skies.</h2>
          </div>
          <div className="uc-grid">
            <div className="uc">
              <h4>Defense &amp; Intelligence</h4>
              <p>See through cloud, smoke and darkness.</p>
            </div>
            <div className="uc">
              <h4>Disaster Response</h4>
              <p>Map floods and damage in the first hours.</p>
            </div>
            <div className="uc">
              <h4>Environmental Monitoring</h4>
              <p>Track deforestation and land change.</p>
            </div>
            <div className="uc">
              <h4>Urban Planning</h4>
              <p>Track construction and city growth.</p>
            </div>
          </div>
        </div>
      </section>

      {/* Pipeline */}
      <section className="cap-strip" id="pipeline">
        <div className="cap-strip-inner">
          <div className="cs-head">
            <h2>Five stages. One request.</h2>
          </div>
          <div className="pipe">
            <div className="pstep">
              <div className="pn">01</div>
              <h4>Ingest</h4>
              <p>Upload a SAR image (TIFF, PNG or JPEG).</p>
            </div>
            <div className="pstep">
              <div className="pn">02</div>
              <h4>Encode</h4>
              <p>Encode the image for the model.</p>
            </div>
            <div className="pstep">
              <div className="pn">03</div>
              <h4>Translate</h4>
              <p>Predict the optical image.</p>
            </div>
            <div className="pstep">
              <div className="pn">04</div>
              <h4>Decode</h4>
              <p>Rebuild the full-colour image.</p>
            </div>
            <div className="pstep">
              <div className="pn">05</div>
              <h4>Describe</h4>
              <p>Write the scene summary and report.</p>
            </div>
          </div>
        </div>
      </section>

      {/* Performance */}
      <section className="cap-strip alt" id="metrics">
        <div className="cap-strip-inner">
          <div className="cs-head">
            <h2>Measured against the state of the art.</h2>
          </div>
          <div className="perf-grid">
            <div className="perf">
              <div className="lbl">PSNR ↑</div>
              <div className="pv">18.32 <small>dB</small></div>
              <div className="pd">vs 16.69 bridge · <b>+1.64</b></div>
            </div>
            <div className="perf">
              <div className="lbl">SSIM ↑</div>
              <div className="pv">0.306</div>
              <div className="pd">vs 0.257 bridge · <b>+0.048</b></div>
            </div>
            <div className="perf">
              <div className="lbl">SAM ↓</div>
              <div className="pv">6.27<small>°</small></div>
              <div className="pd">vs 7.59° bridge · <b>−1.32°</b></div>
            </div>
            <div className="perf">
              <div className="lbl">LPIPS ↓</div>
              <div className="pv">0.823</div>
              <div className="pd">vs 0.768 bridge · <b style={{ color: 'var(--warn)' }}>+0.056</b></div>
            </div>
          </div>
        </div>
      </section>

      {/* Team / CTA */}
      <section className="cap-strip" id="team">
        <div className="cap-strip-inner cta-wrap">
          <div className="cta-section">
            <h2>Ready when you need ground truth.</h2>
            <p>
              Upload a SAR scene to get started.
            </p>
            <div className="actions">
              <button className="btn primary" onClick={() => onNavigate('upload')}>
                Launch Console →
              </button>
              <button className="btn ghost" onClick={() => onNavigate('docs')}>Read the docs</button>
            </div>
          </div>
          <div className="team-card">
            <div className="lbl hi">Team</div>
            <div className="tm">
              <div className="tm-av">AH</div>
              <div><b>Arsalan Hassan</b><small>22F-3050 · ML &amp; Backend</small></div>
            </div>
            <div className="tm">
              <div className="tm-av">KS</div>
              <div><b>Khizra Shehzadi</b><small>22F-3592 · Research &amp; Eval</small></div>
            </div>
            <div className="tm">
              <div className="tm-av">MH</div>
              <div><b>Muhammad Hashir</b><small>22F-3294 · Frontend &amp; UX</small></div>
            </div>
            <div className="tm adv">
              <div className="tm-av sup">UG</div>
              <div><b>Dr Usman Ghous</b><small>Supervisor · FAST-NUCES</small></div>
            </div>
          </div>
        </div>
      </section>

    </section>
  )
}
