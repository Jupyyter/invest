import yfinance as yf
import pandas as pd
import requests
import datetime
import os
import re
import json
from flask import Flask, jsonify, request
import threading
import webbrowser
import time

app = Flask(__name__)

# Folder with saved conditions: must be created manually, next to this python file
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
COND_DIR = os.path.join(BASE_DIR, "savedConditions")

VALUE_TYPES = {"open", "high", "low", "close", "sma", "lowPivot", "highPivot", "quickLow", "quickHigh"}
ALLOWED_OPS = {">", "<", ">=", "<=", "==", "!="}

HTML_CONTENT = r"""
<!DOCTYPE html>
<html>
<head>
    <title>Advanced Strategy Simulator & 2D Chart</title>
    <script src="https://unpkg.com/lightweight-charts@5.2.1/dist/lightweight-charts.standalone.production.js"></script>
    <style>
        body { font-family: Arial, sans-serif; text-align: center; margin-top: 20px; background-color: #131722; color: white; margin-bottom: 20px; overflow-x: hidden; }
        
        .controls { margin-bottom: 15px; display: flex; justify-content: center; align-items: center; gap: 15px; flex-wrap: wrap; }
        
        .search-container { position: relative; width: 200px; text-align: left; }
        #ticker-input { width: 100%; padding: 10px; font-size: 15px; border-radius: 5px; background: #2B2B43; color: white; border: 1px solid #434651; outline: none; box-sizing: border-box; }
        #ticker-input:focus { border-color: #26a69a; }
        
        .autocomplete-items { position: absolute; border: 1px solid #434651; border-top: none; z-index: 99; top: 100%; left: 0; right: 0; background-color: #2B2B43; max-height: 250px; overflow-y: auto; border-radius: 0 0 5px 5px; box-shadow: 0 4px 12px rgba(0,0,0,0.5); display: none; }
        .autocomplete-items div { padding: 10px; cursor: pointer; border-bottom: 1px solid #131722; display: flex; justify-content: space-between; align-items: center; }
        .autocomplete-items div:hover { background-color: #434651; }
        .symbol-text { font-weight: bold; color: #26a69a; font-size: 1em; }
        .name-text { font-size: 0.8em; color: #a3a6af; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 65%; text-align: right;}

        .tf-group { display: flex; align-items: center; background: #2B2B43; padding: 5px 10px; border-radius: 5px; border: 1px solid #434651; gap: 8px;}
        .tf-label { color: #a3a6af; font-size: 12px; font-weight: bold; letter-spacing: 0.5px; margin-right: 2px;}
        
        #tf-num, #tf-unit, #candle-interval, #invest-amount { padding: 6px; border-radius: 4px; border: 1px solid #434651; background: #131722; color: white; font-size: 15px; outline: none; cursor: pointer;}
        #tf-num, #invest-amount { width: 55px; text-align: center; }
        
        .price-container { background: #2B2B43; padding: 8px 15px; border-radius: 5px; border: 1px solid #434651; font-size: 1em; }
        .price { font-size: 1.2em; font-weight: bold; }
        .up { color: #26a69a; }
        .down { color: #ef5350; }
        .neutral { color: #d1d4dc; }
        
        .sim-controls-group { display: flex; align-items: center; background: #2B2B43; padding: 5px 5px 5px 15px; border-radius: 5px; border: 1px solid #434651; gap: 10px;}
        #sim-btn { padding: 8px 15px; font-size: 15px; border-radius: 4px; background: #2962FF; color: white; border: none; cursor: pointer; font-weight: bold; transition: 0.2s; }
        #sim-btn:hover { opacity: 0.8; }
        #sim-btn.active { background: #ef5350; }

        #builder-toggle { padding: 9px 14px; font-size: 14px; border-radius: 5px; background: #2B2B43; color: white; border: 1px solid #434651; cursor: pointer; font-weight: bold; }
        #builder-toggle:hover { border-color: #2962FF; }
        
        #sim-stats-wrapper { display: none; flex-direction: column; align-items: center; margin-bottom: 15px;}
        #sim-stats { background: rgba(41, 98, 255, 0.1); padding: 12px 20px; border-radius: 5px; border: 1px solid #2962FF; font-size: 1.2em; display: flex; justify-content: center; gap: 30px; width: fit-content; }
        .stat-label { color: #a3a6af; font-size: 0.9em; text-transform: uppercase; letter-spacing: 1px;}
        .stat-value { font-weight: bold; font-size: 1.2em; }
        .sim-subtitle { font-size: 0.85em; color: #FFEB3B; margin-top: 5px; font-weight: bold; }

        /* Strategy builder panel */
        #builder-panel { display: none; flex-direction: column; align-items: stretch; width: 95%; max-width: 1100px; margin: 0 auto 15px auto; gap: 15px; text-align: left; }
        .panel-col { background: #2B2B43; border: 1px solid #434651; border-radius: 6px; padding: 12px 15px; box-sizing: border-box; }
        .panel-col h3 { margin: 0 0 8px 0; color: #d1d4dc; font-size: 1em; display: flex; justify-content: space-between; align-items: center; }
        .hint { color: #a3a6af; font-size: 0.8em; margin-bottom: 8px; line-height: 1.4; }
        #cond-name { width: 100%; max-width: 400px; padding: 8px; box-sizing: border-box; border-radius: 4px; background: #131722; color: white; border: 1px solid #434651; margin-bottom: 8px; font-size: 14px; }
        .rule-row { display: flex; gap: 8px; align-items: center; margin-bottom: 6px; flex-wrap: wrap; }
        .operand { display: inline-flex; align-items: center; gap: 3px; }
        .rule-row select, .rule-row input { padding: 5px; border-radius: 4px; background: #131722; color: white; border: 1px solid #434651; font-size: 13px; }
        .idx-input { width: 52px; }
        .val-input { width: 90px; }
        .bracket { color: #a3a6af; font-weight: bold; }
        .small-btn { padding: 6px 12px; border-radius: 4px; border: 1px solid #434651; background: #131722; color: white; cursor: pointer; font-size: 13px; }
        .small-btn:hover { border-color: #2962FF; }
        .save-btn { background: #26a69a; border-color: #26a69a; font-weight: bold; }
        .del-btn { background: #ef5350; border-color: #ef5350; font-weight: bold; padding: 5px 10px; }
        .del-btn:hover { background: #d32f2f; border-color: #d32f2f; }
        .row-btns { display: flex; gap: 8px; margin-top: 8px; }
        .msg { margin-top: 8px; font-size: 0.85em; min-height: 1em; }
        .msg.ok { color: #26a69a; }
        .msg.err { color: #ff5252; }
        .saved-item { padding: 8px 0; border-bottom: 1px solid #131722; }
        .saved-head { display: flex; align-items: flex-start; gap: 8px; }
        .saved-head input[type=checkbox] { margin-top: 3px; cursor: pointer; }
        .saved-info { flex: 1; }
        .saved-name { font-weight: bold; color: #d1d4dc; }
        .saved-desc { font-size: 0.78em; color: #a3a6af; margin-top: 2px; }
        .saved-editor { margin-top: 8px; padding: 10px; background: #1b1e2e; border: 1px solid #434651; border-radius: 4px; }

        h1 { color: #d1d4dc; margin-bottom: 10px; }
        
        /* The Visual Borders & Box Trapping */
        #chart-wrapper { 
            width: 95%; 
            margin: 0 auto; 
            position: relative; 
            padding: 4px;
            background: #2B2B43;
            border: 2px solid #2962FF; 
            border-radius: 8px;
            box-shadow: 0px 0px 20px rgba(41, 98, 255, 0.2);
        }
        #chart-container { 
            width: 100%; 
            height: 65vh; 
            background: #131722; 
            border-radius: 4px; 
            cursor: grab; 
            overflow: hidden;
        }
        #chart-container:active { cursor: grabbing; }
        
        #recenter-btn { position: absolute; bottom: 25px; left: 25px; z-index: 100; padding: 8px 15px; background: rgba(43, 43, 67, 0.9); border: 1px solid #434651; color: white; border-radius: 4px; cursor: pointer; font-size: 12px; display: none; font-weight: bold;}
        #recenter-btn:hover { background: #2962FF; }

        #error-log { color: #ff5252; margin-top: 15px; font-family: monospace; font-weight: bold; font-size: 1.1em; }
    </style>
</head>
<body>
    <h1>Advanced Pivot Algorithm Simulator</h1>
    
    <div class="controls">
        <div class="search-container">
            <input type="text" id="ticker-input" placeholder="Search (AAPL, BTC)..." autocomplete="off">
            <div id="autocomplete-list" class="autocomplete-items"></div>
        </div>
        
        <div class="tf-group">
            <span class="tf-label">PERIOD:</span>
            <input type="number" id="tf-num" value="5" min="1">
            <select id="tf-unit">
                <option value="h">Hours</option>
                <option value="d" selected>Days</option>
                <option value="w">Weeks</option>
                <option value="mo">Months</option>
                <option value="y">Years</option>
            </select>
        </div>
        
        <div class="tf-group">
            <span class="tf-label">CANDLE:</span>
            <select id="candle-interval">
                <option value="1m">1 Min</option>
                <option value="5m" selected>5 Min</option>
                <option value="15m">15 Min</option>
                <option value="1h">1 Hour</option>
                <option value="1d">1 Day</option>
            </select>
        </div>
        
        <div class="price-container">
            Price: <span class="price neutral" id="price-display">Loading...</span>
        </div>

        <button id="builder-toggle">Conditions &#9662;</button>
        
        <div class="sim-controls-group">
            <span class="tf-label">INVEST:</span>
            <span style="color: #26a69a; font-weight: bold;">$</span>
            <input type="number" id="invest-amount" value="100" min="1">
            <button id="sim-btn">Simulate Strategy</button>
        </div>
    </div>

    <div id="builder-panel">
        <div class="panel-col">
            <h3>Create condition</h3>
            <div class="hint">
                A condition is a list of rules; all rules must be true (AND). Nothing is saved until you press Save.<br>
                The number in [ ] picks which one: <b>0 = latest, 1 = the one before, 2 = two before...</b>
                For Close/Open/High/Low/SMA/Quick it counts candles back. For Local Low/High it counts swing points back.
                SMA( ) is the number of candles averaged.
            </div>
            <input type="text" id="cond-name" placeholder="Condition name (this will be the file name)" maxlength="60">
            <div id="rules-box"></div>
            <div class="row-btns">
                <button class="small-btn" id="add-rule-btn">+ Add rule</button>
                <button class="small-btn save-btn" id="save-cond-btn">Save condition</button>
            </div>
            <div id="builder-msg" class="msg"></div>
        </div>
        <div class="panel-col">
            <h3>Saved conditions <button class="small-btn" id="refresh-cond-btn">&#8635; Refresh</button></h3>
            <div class="hint">Check the ones to use: a BUY happens only when ALL checked conditions are true at the same time. Use View / Edit to see or change the rules of a saved condition.</div>
            <div id="saved-list"></div>
        </div>
    </div>
    
    <div id="sim-stats-wrapper">
        <div id="sim-stats">
            <div><span class="stat-label">Total Trades:</span> <span class="stat-value neutral" id="sim-trades">0</span></div>
            <div><span class="stat-label">Win Rate:</span> <span class="stat-value neutral" id="sim-winrate">0%</span></div>
            <div><span class="stat-label">Total P/L:</span> <span class="stat-value neutral" id="sim-profit">$0.00</span></div>
        </div>
        <div class="sim-subtitle" id="sim-subtitle"></div>
    </div>
    
    <div id="chart-wrapper">
        <div id="chart-container"></div>
        <button id="recenter-btn">&#8982; Recenter Camera</button>
    </div>
    
    <div id="error-log"></div>

    <script>
        const priceDisplay = document.getElementById('price-display');
        const tickerInput = document.getElementById('ticker-input');
        const autocompleteList = document.getElementById('autocomplete-list');
        const errorLog = document.getElementById('error-log');
        const container = document.getElementById('chart-container');
        
        const tfNum = document.getElementById('tf-num');
        const tfUnit = document.getElementById('tf-unit');
        const candleInterval = document.getElementById('candle-interval');
        
        const simBtn = document.getElementById('sim-btn');
        const simStatsWrapper = document.getElementById('sim-stats-wrapper');
        const simSubtitle = document.getElementById('sim-subtitle');
        const investInput = document.getElementById('invest-amount');
        const recenterBtn = document.getElementById('recenter-btn');
        
        let chart = null;
        let candlestickSeries = null;
        let zigzagSeries = null;
        let markersPlugin = null;
        
        let currentTrackingAsset = "BTC-USD";
        let searchTimeout = null;
        
        let isSimulating = false;
        let lastFetchedData = []; 
        let isResettingZoom = false;
        let needsReset = false;   // true until the camera has been reset for the newly selected asset/settings
        let resetTimer = null;

        // Camera Boundary Constraints limits
        let globalMinPrice = 0;
        let globalMaxPrice = 0;
        let maxLogical = 0;

        tickerInput.value = currentTrackingAsset;

        try {
            chart = LightweightCharts.createChart(container, {
                width: container.offsetWidth,
                height: container.offsetHeight,
                hoveredSeriesOnTop: false,
                layout: { background: { type: 'solid', color: '#131722' }, textColor: '#d1d4dc', },
                grid: { vertLines: { color: '#2B2B43' }, horzLines: { color: '#2B2B43' }, },
                crosshair: { mode: 0 },
                rightPriceScale: { autoScale: false, },
                timeScale: { timeVisible: true, secondsVisible: false, },
                handleScroll: { 
                    mouseWheel: false, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: true
                },
                handleScale: { 
                    axisPressedMouseMove: { price: true, time: true }, mouseWheel: false, pinch: false
                }
            });
            
            candlestickSeries = chart.addSeries(LightweightCharts.CandlestickSeries, {
                upColor: '#26a69a', downColor: '#ef5350', borderVisible: false,
                wickUpColor: '#26a69a', wickDownColor: '#ef5350',
            });
            
            zigzagSeries = chart.addSeries(LightweightCharts.LineSeries, {
                color: '#FFFF00',
                lineWidth: 3, 
                crosshairMarkerVisible: false, 
                lastValueVisible: false,
                priceLineVisible: false
            });

            // Lightweight Charts v5 moved markers into a plugin; fall back to the old API if present
            if (typeof LightweightCharts.createSeriesMarkers === 'function') {
                markersPlugin = LightweightCharts.createSeriesMarkers(candlestickSeries, []);
            }

            chart.timeScale().subscribeVisibleLogicalRangeChange(() => {
                if (!isResettingZoom && lastFetchedData.length > 0) recenterBtn.style.display = "block";
                checkCameraBounds(); 
            });

        } catch (e) {
            errorLog.innerText = "Chart Library Error: " + e.message;
        }

        // Bumped every time the camera is deliberately reset, so stale snapshots never override a reset
        let cameraVersion = 0;

        // Draws the zigzag line + markers without letting the time/price scale drift while the series update
        function applyOverlays(zigzagPoints, markers) {
            const ts = chart.timeScale();
            const pScale = chart.priceScale('right');
            const savedX = ts.getVisibleLogicalRange();
            const savedY = pScale.getVisibleRange();
            const versionAtStart = cameraVersion;

            isClamping = true; // pause bounds-clamping while the series update

            if (zigzagSeries) zigzagSeries.setData(zigzagPoints);
            setMarkersSafe(markers);

            const restore = () => {
                if (versionAtStart !== cameraVersion) return; // a camera reset happened, don't override it
                if (savedX) ts.setVisibleLogicalRange(savedX);
                if (savedY) pScale.setVisibleRange(savedY);
            };

            restore();
            requestAnimationFrame(() => {
                restore();
                requestAnimationFrame(() => {
                    restore();
                    isClamping = false;
                });
            });
        }

        function setMarkersSafe(markers) {
            if (markersPlugin) markersPlugin.setMarkers(markers);
            else if (candlestickSeries && typeof candlestickSeries.setMarkers === 'function') candlestickSeries.setMarkers(markers);
        }

        // --- CAMERA TRAP SYSTEM (Bounds Clamping) ---
        let isClamping = false;
        function checkCameraBounds() {
            if (isResettingZoom || !lastFetchedData.length || isClamping) return;

            const paddingX = 10;
            let pricePadding = (globalMaxPrice - globalMinPrice) * 0.1;
            if (pricePadding === 0) pricePadding = globalMaxPrice * 0.01;
            const maxAllowedPrice = globalMaxPrice + pricePadding;
            const minAllowedPrice = globalMinPrice - pricePadding;

            // Tolerances: the chart rounds ranges internally, so a range we just set reads back
            // very slightly different. Without a tolerance that tiny difference re-triggers the
            // clamp over and over, which is what made the camera jitter and teleport.
            const EPS_X = 0.05;                                        // in bars
            const EPS_Y = (maxAllowedPrice - minAllowedPrice) * 0.0005; // in price

            // X-axis
            const tScale = chart.timeScale();
            const tRange = tScale.getVisibleLogicalRange();
            let xChanged = false, newXFrom = 0, newXTo = 0;
            if (tRange) {
                const minX = -paddingX, maxX = maxLogical + paddingX;
                const xSpan = tRange.to - tRange.from;
                newXFrom = tRange.from; newXTo = tRange.to;
                if (xSpan >= (maxX - minX) - EPS_X) {
                    if (Math.abs(tRange.from - minX) > EPS_X || Math.abs(tRange.to - maxX) > EPS_X) {
                        newXFrom = minX; newXTo = maxX; xChanged = true;
                    }
                } else if (tRange.from < minX - EPS_X) {
                    newXFrom = minX; newXTo = minX + xSpan; xChanged = true;
                } else if (tRange.to > maxX + EPS_X) {
                    newXTo = maxX; newXFrom = maxX - xSpan; xChanged = true;
                }
            }

            // Y-axis
            const pScale = chart.priceScale('right');
            const pRange = pScale.getVisibleRange();
            let yChanged = false, newYFrom = 0, newYTo = 0;
            if (pRange) {
                const ySpan = pRange.to - pRange.from;
                newYFrom = pRange.from; newYTo = pRange.to;
                if (ySpan >= (maxAllowedPrice - minAllowedPrice) - EPS_Y) {
                    if (Math.abs(pRange.from - minAllowedPrice) > EPS_Y || Math.abs(pRange.to - maxAllowedPrice) > EPS_Y) {
                        newYFrom = minAllowedPrice; newYTo = maxAllowedPrice; yChanged = true;
                    }
                } else if (pRange.from < minAllowedPrice - EPS_Y) {
                    newYFrom = minAllowedPrice; newYTo = minAllowedPrice + ySpan; yChanged = true;
                } else if (pRange.to > maxAllowedPrice + EPS_Y) {
                    newYTo = maxAllowedPrice; newYFrom = maxAllowedPrice - ySpan; yChanged = true;
                }
            }

            if (!xChanged && !yChanged) return;

            isClamping = true;
            try {
                if (xChanged) tScale.setVisibleLogicalRange({ from: newXFrom, to: newXTo });
                if (yChanged) pScale.setVisibleRange({ from: newYFrom, to: newYTo });
            } finally {
                requestAnimationFrame(() => { isClamping = false; });
            }
        }

        // Listen on the document so the clamp still runs when the mouse leaves the chart mid-drag
        document.addEventListener('mousemove', checkCameraBounds);
        document.addEventListener('mouseup', checkCameraBounds);
        container.addEventListener('touchmove', checkCameraBounds);
        container.addEventListener('touchend', checkCameraBounds);

        // --- 2D ZOOM WITH BOUNDARIES ---
        container.addEventListener('wheel', (event) => {
            // Always stop the page from scrolling while the cursor is over the chart
            event.preventDefault();

            if (!lastFetchedData.length || isClamping) return;

            // Don't zoom while a mouse button is held (i.e. while dragging the chart).
            // The chart library takes a snapshot of the visible ranges when a drag starts and keeps
            // computing the view from that snapshot, so changing the ranges mid-drag made the two
            // fight each other and the graphic distorted.
            if (event.buttons !== 0) return;
            
            const zoomIn = event.deltaY < 0;
            const zoomFactor = zoomIn ? 0.90 : 1.10; 
            
            const paddingX = 10;
            let pricePadding = (globalMaxPrice - globalMinPrice) * 0.1;
            if (pricePadding === 0) pricePadding = globalMaxPrice * 0.01;
            const maxAllowedPrice = globalMaxPrice + pricePadding;
            const minAllowedPrice = globalMinPrice - pricePadding;

            // When zooming in, stop BOTH axes as soon as either one reaches its minimum span.
            // (Before, the width stopped at 10 candles while the height kept zooming, so the chart only grew taller.)
            if (zoomIn) {
                const tr = chart.timeScale().getVisibleLogicalRange();
                const pr = chart.priceScale('right').getVisibleRange();
                const minYSpan = (maxAllowedPrice - minAllowedPrice) * 0.005;
                if (tr && (tr.to - tr.from) * zoomFactor < 10) return;
                if (pr && Math.abs(pr.to - pr.from) * zoomFactor < minYSpan) return;
            }

            // Zoom X
            const timeScale = chart.timeScale();
            const timeRange = timeScale.getVisibleLogicalRange();
            if (timeRange) {
                const timeCenter = (timeRange.to + timeRange.from) / 2;
                let newTimeSpan = (timeRange.to - timeRange.from) * zoomFactor;
                
                if (newTimeSpan > maxLogical + (paddingX * 2)) newTimeSpan = maxLogical + (paddingX * 2);
                if (newTimeSpan < 10) newTimeSpan = 10; 

                let newFrom = timeCenter - newTimeSpan / 2;
                let newTo = timeCenter + newTimeSpan / 2;
                
                if (newFrom < -paddingX) { newFrom = -paddingX; newTo = newFrom + newTimeSpan; }
                if (newTo > maxLogical + paddingX) { newTo = maxLogical + paddingX; newFrom = newTo - newTimeSpan; }
                
                timeScale.setVisibleLogicalRange({ from: newFrom, to: newTo });
            }

            // Zoom Y
            const priceScale = chart.priceScale('right');
            const priceRange = priceScale.getVisibleRange(); 
            if (priceRange) {
                const priceCenter = (priceRange.to + priceRange.from) / 2;
                let newPriceSpan = Math.abs(priceRange.to - priceRange.from) * zoomFactor;
                
                const maxAllowedSpan = maxAllowedPrice - minAllowedPrice;
                if (newPriceSpan > maxAllowedSpan) newPriceSpan = maxAllowedSpan;
                if (newPriceSpan < maxAllowedSpan * 0.005) newPriceSpan = maxAllowedSpan * 0.005;

                let newFrom = priceCenter - newPriceSpan / 2;
                let newTo = priceCenter + newPriceSpan / 2;

                if (newTo > maxAllowedPrice) { newTo = maxAllowedPrice; newFrom = newTo - newPriceSpan; }
                if (newFrom < minAllowedPrice) { newFrom = minAllowedPrice; newTo = newFrom + newPriceSpan; }

                priceScale.setVisibleRange({ from: newFrom, to: newTo });
            }
        }, { passive: false });

        // --- CAMERA RESET (used by the button AND automatically on every asset/settings change) ---
        function resetCamera() {
            if (!lastFetchedData.length) return;

            cameraVersion++;
            isResettingZoom = true;
            clearTimeout(resetTimer);
            recenterBtn.style.display = "none";

            let pad = (globalMaxPrice - globalMinPrice) * 0.05;
            if (pad === 0) pad = globalMaxPrice * 0.01;

            chart.priceScale('right').setAutoScale(false);
            chart.timeScale().fitContent();
            chart.priceScale('right').setVisibleRange({
                from: globalMinPrice - pad,
                to: globalMaxPrice + pad
            });

            resetTimer = setTimeout(() => {
                isResettingZoom = false;
                recenterBtn.style.display = "none";
            }, 200);
        }

        recenterBtn.addEventListener('click', resetCamera);

        // Wipe all markers and the zigzag line
        function resetSimulation() {
            isSimulating = false;
            simBtn.innerText = "Simulate Strategy";
            simBtn.classList.remove("active");
            simStatsWrapper.style.display = "none";
            
            setMarkersSafe([]);
            if (zigzagSeries) zigzagSeries.setData([]);
        }

        // Called whenever the asset or the period/candle settings change
        function switchAsset() {
            resetSimulation();
            if (candlestickSeries) candlestickSeries.setData([]);
            lastFetchedData = [];
            needsReset = true;
            fetchChartData(true);
        }

        tfUnit.addEventListener('change', switchAsset);
        tfNum.addEventListener('change', switchAsset);
        candleInterval.addEventListener('change', switchAsset);

        simBtn.addEventListener('click', () => {
            if (isSimulating) {
                resetSimulation();
            } else {
                isSimulating = true;
                simBtn.innerText = "Stop Sim";
                simBtn.classList.add("active");
                simStatsWrapper.style.display = "flex";
                runSimulation(lastFetchedData);
            }
        });

        investInput.addEventListener('input', () => {
            if (isSimulating && lastFetchedData.length > 0) runSimulation(lastFetchedData);
        });

        // ============================================================
        // --- CONDITION BUILDER ---
        // ============================================================
        // A rule is:  left  operator  right.  Each side is an "operand":
        //   { type: 'close'|'open'|'high'|'low'|'quickLow'|'quickHigh', n: 0 }  n = candles back (0 = current candle)
        //   { type: 'sma', period: 20, n: 0 }   average of the last `period` closes, as it was n candles back
        //   { type: 'lowPivot'|'highPivot', n: 0 }   the n-th latest confirmed local low / high (0 = latest)
        //   { type: 'num', value: 100 }   a fixed number (right side only)
        const OPERAND_TYPES = [
            ['close', 'Close'], ['open', 'Open'], ['high', 'High'], ['low', 'Low'],
            ['sma', 'SMA'],
            ['lowPivot', 'Local Low'], ['highPivot', 'Local High'],
            ['quickLow', 'Quick Low (1/0)'], ['quickHigh', 'Quick High (1/0)']
        ];
        const OPERATORS = ['>', '<', '>=', '<=', '==', '!='];
        const TYPE_LABELS = {};
        OPERAND_TYPES.forEach(p => { TYPE_LABELS[p[0]] = p[1].split(' (')[0]; });

        const rulesBox = document.getElementById('rules-box');
        const condNameInput = document.getElementById('cond-name');
        const builderMsg = document.getElementById('builder-msg');
        const savedList = document.getElementById('saved-list');
        const builderPanel = document.getElementById('builder-panel');

        let builderRules = [];
        let savedConditions = [];
        let activeNames = new Set();

        function newRule() {
            return { left: { type: 'close', n: 0 }, op: '>', right: { type: 'sma', period: 20, n: 0 } };
        }

        function cloneRules(rules) { return JSON.parse(JSON.stringify(rules)); }

        function operandText(o) {
            if (o.type === 'num') return String(o.value);
            if (o.type === 'sma') return 'SMA(' + o.period + ')[' + o.n + ']';
            return TYPE_LABELS[o.type] + '[' + o.n + ']';
        }

        function describeCondition(c) {
            return c.clauses.map(cl => operandText(cl.left) + ' ' + cl.op + ' ' + operandText(cl.right)).join('  AND  ');
        }

        function setMsg(el, text, ok) {
            el.innerText = text;
            el.className = 'msg ' + (ok ? 'ok' : 'err');
        }

        function setOperandType(o, t) {
            Object.keys(o).forEach(k => delete o[k]);
            o.type = t;
            if (t === 'num') o.value = 0;
            else { o.n = 0; if (t === 'sma') o.period = 20; }
        }

        function makeSelect(pairs, value, onChange) {
            const sel = document.createElement('select');
            pairs.forEach(p => {
                const opt = document.createElement('option');
                opt.value = p[0];
                opt.textContent = p[1];
                if (p[0] === value) opt.selected = true;
                sel.appendChild(opt);
            });
            sel.addEventListener('change', () => onChange(sel.value));
            return sel;
        }

        function makeInput(value, isInt, onChange) {
            const inp = document.createElement('input');
            inp.type = 'number';
            inp.step = isInt ? '1' : 'any';
            if (isInt) inp.min = '0';
            inp.value = value;
            inp.className = isInt ? 'idx-input' : 'val-input';
            inp.addEventListener('input', () => {
                const v = isInt ? parseInt(inp.value, 10) : parseFloat(inp.value);
                onChange(v);
            });
            return inp;
        }

        function bracket(text) {
            const s = document.createElement('span');
            s.className = 'bracket';
            s.textContent = text;
            return s;
        }

        function operandEditor(o, allowNum, rerender) {
            const wrap = document.createElement('div');
            wrap.className = 'operand';
            const pairs = (allowNum ? [['num', 'Number']] : []).concat(OPERAND_TYPES);
            wrap.appendChild(makeSelect(pairs, o.type, t => { setOperandType(o, t); rerender(); }));

            if (o.type === 'num') {
                wrap.appendChild(makeInput(o.value, false, v => { o.value = v; }));
            } else {
                if (o.type === 'sma') {
                    const p = makeInput(o.period, true, v => { o.period = v; });
                    p.title = 'SMA period: how many candles are averaged';
                    wrap.appendChild(bracket('('));
                    wrap.appendChild(p);
                    wrap.appendChild(bracket(')'));
                }
                const idx = makeInput(o.n, true, v => { o.n = v; });
                idx.title = (o.type === 'lowPivot' || o.type === 'highPivot')
                    ? '0 = latest swing point, 1 = the one before, 2 = two before...'
                    : '0 = current candle, 1 = one candle ago, 2 = two candles ago...';
                wrap.appendChild(bracket('['));
                wrap.appendChild(idx);
                wrap.appendChild(bracket(']'));
            }
            return wrap;
        }

        function renderRules(box, rules) {
            box.innerHTML = '';
            const rerender = () => renderRules(box, rules);
            rules.forEach((r, idx) => {
                const row = document.createElement('div');
                row.className = 'rule-row';
                row.appendChild(operandEditor(r.left, false, rerender));
                row.appendChild(makeSelect(OPERATORS.map(o => [o, o]), r.op, v => { r.op = v; }));
                row.appendChild(operandEditor(r.right, true, rerender));

                const del = document.createElement('button');
                del.className = 'small-btn del-btn';
                del.textContent = '\u2715';
                del.title = 'Remove this rule';
                del.addEventListener('click', () => { rules.splice(idx, 1); rerender(); });
                row.appendChild(del);

                box.appendChild(row);
            });
        }

        function validateRules(rules) {
            if (rules.length === 0) return 'Add at least one rule.';
            for (const r of rules) {
                for (const o of [r.left, r.right]) {
                    if (o.type === 'num') {
                        if (typeof o.value !== 'number' || isNaN(o.value)) return 'One of the rules has an empty number.';
                    } else {
                        if (!Number.isInteger(o.n) || o.n < 0) return 'Candle / index values must be whole numbers, 0 or higher.';
                        if (o.type === 'sma' && (!Number.isInteger(o.period) || o.period < 1)) return 'SMA period must be a whole number, 1 or higher.';
                    }
                }
            }
            return null;
        }

        async function postSave(name, rules, overwrite) {
            try {
                const resp = await fetch('/api/conditions/save', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ name: name, clauses: rules, overwrite: !!overwrite })
                });
                return await resp.json();
            } catch (err) {
                return { success: false, error: 'Could not reach the server.' };
            }
        }

        async function saveNewCondition(overwrite) {
            const name = condNameInput.value.trim();
            if (!name) { setMsg(builderMsg, 'Give the condition a name first.', false); return; }
            const err = validateRules(builderRules);
            if (err) { setMsg(builderMsg, err, false); return; }
            const result = await postSave(name, builderRules, overwrite);
            if (result.success) {
                setMsg(builderMsg, 'Saved as "' + result.name + '.json"', true);
                await loadSavedConditions();
            } else if (result.exists) {
                if (confirm('A condition named "' + name + '" already exists. Overwrite it?')) saveNewCondition(true);
            } else {
                setMsg(builderMsg, result.error || 'Could not save.', false);
            }
        }

        function renderSavedList(folderExists) {
            savedList.innerHTML = '';
            if (folderExists === false) {
                const warn = document.createElement('div');
                warn.className = 'hint';
                warn.style.color = '#ff5252';
                warn.textContent = 'Folder "savedConditions" not found. Create it next to the python file, then press Refresh.';
                savedList.appendChild(warn);
                return;
            }
            if (savedConditions.length === 0) {
                const empty = document.createElement('div');
                empty.className = 'hint';
                empty.textContent = 'No saved conditions yet.';
                savedList.appendChild(empty);
                return;
            }

            savedConditions.forEach(c => {
                const item = document.createElement('div');
                item.className = 'saved-item';

                const head = document.createElement('div');
                head.className = 'saved-head';

                const cb = document.createElement('input');
                cb.type = 'checkbox';
                cb.checked = activeNames.has(c.name);
                cb.addEventListener('change', () => {
                    if (cb.checked) activeNames.add(c.name); else activeNames.delete(c.name);
                    if (isSimulating && lastFetchedData.length > 0) runSimulation(lastFetchedData);
                });
                head.appendChild(cb);

                const info = document.createElement('div');
                info.className = 'saved-info';
                const nm = document.createElement('div');
                nm.className = 'saved-name';
                nm.textContent = c.name;
                const ds = document.createElement('div');
                ds.className = 'saved-desc';
                ds.textContent = describeCondition(c);
                info.appendChild(nm);
                info.appendChild(ds);
                head.appendChild(info);

                const toggle = document.createElement('button');
                toggle.className = 'small-btn';
                toggle.textContent = 'View / Edit';
                head.appendChild(toggle);
                item.appendChild(head);

                const editor = document.createElement('div');
                editor.className = 'saved-editor';
                editor.style.display = 'none';
                item.appendChild(editor);

                let draft = null;

                function buildEditor() {
                    editor.innerHTML = '';
                    const box = document.createElement('div');
                    renderRules(box, draft);
                    editor.appendChild(box);

                    const btns = document.createElement('div');
                    btns.className = 'row-btns';
                    const addBtn = document.createElement('button');
                    addBtn.className = 'small-btn';
                    addBtn.textContent = '+ Add rule';
                    addBtn.addEventListener('click', () => { draft.push(newRule()); renderRules(box, draft); });
                    const saveBtn = document.createElement('button');
                    saveBtn.className = 'small-btn save-btn';
                    saveBtn.textContent = 'Save changes';
                    btns.appendChild(addBtn);
                    btns.appendChild(saveBtn);
                    editor.appendChild(btns);

                    const msg = document.createElement('div');
                    msg.className = 'msg';
                    editor.appendChild(msg);

                    saveBtn.addEventListener('click', async () => {
                        const err = validateRules(draft);
                        if (err) { setMsg(msg, err, false); return; }
                        const result = await postSave(c.name, draft, true);
                        if (result.success) {
                            c.clauses = cloneRules(draft);
                            ds.textContent = describeCondition(c);
                            setMsg(msg, 'Changes saved to "' + c.name + '.json"', true);
                            if (isSimulating && activeNames.has(c.name) && lastFetchedData.length > 0) runSimulation(lastFetchedData);
                        } else {
                            setMsg(msg, result.error || 'Could not save.', false);
                        }
                    });
                }

                toggle.addEventListener('click', () => {
                    if (editor.style.display === 'none') {
                        draft = cloneRules(c.clauses);
                        buildEditor();
                        editor.style.display = 'block';
                        toggle.textContent = 'Close';
                    } else {
                        editor.style.display = 'none';
                        toggle.textContent = 'View / Edit';
                    }
                });

                savedList.appendChild(item);
            });
        }

        async function loadSavedConditions() {
            try {
                const resp = await fetch('/api/conditions');
                const result = await resp.json();
                savedConditions = result.conditions || [];
                // forget checked names that no longer exist as files
                const existing = new Set(savedConditions.map(c => c.name));
                activeNames = new Set([...activeNames].filter(n => existing.has(n)));
                renderSavedList(result.folderExists);
                if (isSimulating && lastFetchedData.length > 0) runSimulation(lastFetchedData);
            } catch (err) {
                console.error(err);
            }
        }

        document.getElementById('add-rule-btn').addEventListener('click', () => {
            builderRules.push(newRule());
            renderRules(rulesBox, builderRules);
        });
        document.getElementById('save-cond-btn').addEventListener('click', () => saveNewCondition(false));
        document.getElementById('refresh-cond-btn').addEventListener('click', loadSavedConditions);
        document.getElementById('builder-toggle').addEventListener('click', () => {
            builderPanel.style.display = (builderPanel.style.display === 'flex') ? 'none' : 'flex';
        });

        builderRules.push(newRule());
        renderRules(rulesBox, builderRules);
        loadSavedConditions();

        function getActiveConditions() {
            return savedConditions.filter(c => activeNames.has(c.name));
        }

        // Builds a zigzag series with EXACTLY one entry per candle (same times as the candle series).
        // Pivots keep their value, bars in between are linearly interpolated (visually identical to the
        // straight segments the line already drew), bars outside the first/last pivot are whitespace.
        // Keeping both series on an identical time list prevents the chart's internal time axis from
        // ever being built from a much shorter list (which squashed the line + markers to the left).
        function buildAlignedZigzag(data, pivots) {
            const timeToIdx = new Map();
            for (let i = 0; i < data.length; i++) timeToIdx.set(data[i].time, i);

            // pivots -> [{idx, price}], sorted by candle index, one pivot per index (last wins)
            let pts = [];
            for (const p of pivots) {
                const idx = timeToIdx.get(p.time);
                if (idx === undefined) continue;
                pts.push({ idx: idx, price: p.price });
            }
            pts.sort((a, b) => a.idx - b.idx);
            const clean = [];
            for (const p of pts) {
                if (clean.length && clean[clean.length - 1].idx === p.idx) clean[clean.length - 1] = p;
                else clean.push(p);
            }

            const out = new Array(data.length);
            for (let i = 0; i < data.length; i++) out[i] = { time: data[i].time }; // whitespace by default

            if (clean.length === 1) {
                out[clean[0].idx] = { time: data[clean[0].idx].time, value: clean[0].price };
            }
            for (let k = 0; k < clean.length - 1; k++) {
                const a = clean[k], b = clean[k + 1];
                const span = b.idx - a.idx;
                for (let i = a.idx; i <= b.idx; i++) {
                    const v = a.price + (b.price - a.price) * ((i - a.idx) / span);
                    out[i] = { time: data[i].time, value: v };
                }
            }
            return out;
        }

        function runSimulation(data) {
            if (!isSimulating) return;

            const activeConds = getActiveConditions();
            if (activeConds.length === 0) {
                simSubtitle.innerText = 'No condition selected: open "Conditions" and check at least one saved condition to enable BUYs.';
            } else {
                simSubtitle.innerText = 'BUY when ALL of these are true: ' + activeConds.map(c => c.name).join(' + ') +
                    '. SELL on structural Quick High, or at TP (2R) / SL (below latest Local Low).';
            }
            
            let totalTrades = 0, winningTrades = 0, totalProfit = 0;
            let markers = [];
            let arrExtreme = [], validIdx = []; 
            
            const investAmount = parseFloat(investInput.value) || 100;
            let inPosition = false;
            let entryPrice = 0, stopLoss = 0, takeProfit = 0, unitsBought = 0;

            // Prefix sums of closes (for SMA of any period at any past candle)
            const prefix = new Array(data.length + 1).fill(0);
            for (let i = 0; i < data.length; i++) prefix[i + 1] = prefix[i] + data[i].close;
            // Per-candle quick low / quick high flags (for "Quick Low [n]")
            const qlArr = new Array(data.length).fill(0);
            const qhArr = new Array(data.length).fill(0);

            // n-th latest confirmed local low (wantLow = true) or high (false), as known right now
            const getPivot = (wantLow, k) => {
                let count = 0;
                for (let q = validIdx.length - 1; q >= 0; q--) {
                    const e = arrExtreme[validIdx[q]];
                    if (e.isLow === wantLow) {
                        if (count === k) return e.price;
                        count++;
                    }
                }
                return undefined;
            };

            // Value of an operand at candle index i
            const valueOf = (o, i) => {
                switch (o.type) {
                    case 'num': return Number(o.value);
                    case 'open': case 'high': case 'low': case 'close': {
                        const j = i - o.n;
                        return j < 0 ? undefined : data[j][o.type];
                    }
                    case 'sma': {
                        const j = i - o.n;
                        const p = Math.max(1, o.period | 0);
                        if (j < 0 || j + 1 < p) return undefined;
                        return (prefix[j + 1] - prefix[j + 1 - p]) / p;
                    }
                    case 'lowPivot': return getPivot(true, o.n);
                    case 'highPivot': return getPivot(false, o.n);
                    case 'quickLow': { const j = i - o.n; return j < 0 ? undefined : qlArr[j]; }
                    case 'quickHigh': { const j = i - o.n; return j < 0 ? undefined : qhArr[j]; }
                }
                return undefined;
            };

            const evalClause = (cl, i) => {
                const a = valueOf(cl.left, i);
                const b = valueOf(cl.right, i);
                if (a === undefined || b === undefined || isNaN(a) || isNaN(b)) return false;
                const tol = 1e-9 * Math.max(1, Math.abs(a), Math.abs(b));
                switch (cl.op) {
                    case '>': return a > b;
                    case '<': return a < b;
                    case '>=': return a >= b;
                    case '<=': return a <= b;
                    case '==': return Math.abs(a - b) <= tol;
                    case '!=': return Math.abs(a - b) > tol;
                }
                return false;
            };

            for (let i = 4; i < data.length; i++) {
                const t0 = data[i], t1 = data[i-1], t2 = data[i-2], t3 = data[i-3], t4 = data[i-4];

                const qlA = t2.low > t1.low && t1.low <= t0.low && t3.low > t1.low && t1.high < t0.high;
                const qhA = t2.high < t1.high && t1.high >= t0.high && t3.high < t1.high && t1.low > t0.low;
                
                const noExtremA = !qlA && !qhA;
                const qlB = noExtremA && (t3.low > t2.low && t2.low <= t1.low && t4.low > t2.low && t2.high >= t1.high && t2.low < t0.low);
                const qhB = noExtremA && (t3.high < t2.high && t2.high >= t1.high && t4.high < t2.high && t2.low <= t1.low && t2.high > t0.high);
                
                const isQuickLow = qlA || qlB;
                const isQuickHigh = qhA || qhB;
                qlArr[i] = isQuickLow ? 1 : 0;
                qhArr[i] = isQuickHigh ? 1 : 0;

                if (isQuickLow || isQuickHigh) {
                    let isLow = isQuickLow;
                    let extTime = isQuickLow ? (qlA ? t1.time : t2.time) : (qhA ? t1.time : t2.time);
                    let extPrice = isQuickLow ? (qlA ? t1.low : t2.low) : (qhA ? t1.high : t2.high);
                    
                    let extObj = { time: extTime, price: extPrice, isLow: isLow };
                    let currentIdx = arrExtreme.length;
                    arrExtreme.push(extObj);
                    
                    if (validIdx.length === 0) {
                        validIdx.push(currentIdx);
                    } else {
                        let lastValidExt = arrExtreme[validIdx[validIdx.length - 1]];
                        if (isLow !== lastValidExt.isLow) {
                            validIdx.push(currentIdx);
                        } else {
                            let keepNew = isLow ? (extPrice < lastValidExt.price) : (extPrice > lastValidExt.price);
                            if (keepNew) validIdx[validIdx.length - 1] = currentIdx;
                        }
                    }
                }
                
                if (inPosition) {
                    let sellPrice = 0, sellReason = "";
                    if (t0.low <= stopLoss) { sellPrice = stopLoss; sellReason = "SL"; }
                    else if (t0.high >= takeProfit) { sellPrice = takeProfit; sellReason = "TP"; }
                    else if (isQuickHigh) { sellPrice = t0.close; sellReason = "Struct"; }
                    
                    if (sellPrice > 0) {
                        const profit = (unitsBought * sellPrice) - investAmount;
                        totalTrades++;
                        totalProfit += profit;
                        if (profit > 0) winningTrades++;
                        
                        const markerColor = profit >= 0 ? '#26a69a' : '#ef5350';
                        markers.push({ time: t0.time, position: 'aboveBar', color: markerColor, shape: 'arrowDown', text: `SELL ${sellReason} (${profit >= 0 ? '+' : ''}$${profit.toFixed(2)})` });
                        inPosition = false;
                    }
                } 
                else if (activeConds.length > 0 && activeConds.every(c => c.clauses.every(cl => evalClause(cl, i)))) {
                    entryPrice = t0.close;
                    unitsBought = investAmount / entryPrice;
                    
                    // Structural low used for the stop: the quick-low pivot if there is one,
                    // otherwise the latest confirmed local low below the entry, otherwise this candle's low
                    const latestLow = getPivot(true, 0);
                    let structuralLow;
                    if (isQuickLow) structuralLow = qlA ? t1.low : t2.low;
                    else if (latestLow !== undefined && latestLow < entryPrice) structuralLow = latestLow;
                    else structuralLow = t0.low;

                    let risk = entryPrice - structuralLow;
                    if (risk <= 0) risk = entryPrice * 0.005; 
                    
                    stopLoss = structuralLow * 0.998; 
                    takeProfit = entryPrice + (risk * 2.0); 
                    
                    markers.push({ time: t0.time, position: 'belowBar', color: '#2962FF', shape: 'arrowUp', text: 'BUY' });
                    inPosition = true;
                }
            }

            const pivots = validIdx.map(vi => arrExtreme[vi]);
            const alignedZigzag = buildAlignedZigzag(data, pivots);
            
            applyOverlays(alignedZigzag, markers);

            const winRate = totalTrades > 0 ? ((winningTrades / totalTrades) * 100).toFixed(1) : 0;
            document.getElementById('sim-trades').innerText = totalTrades;
            document.getElementById('sim-winrate').innerText = `${winRate}%`;
            
            const profitEl = document.getElementById('sim-profit');
            profitEl.innerText = `${totalProfit >= 0 ? '+' : '-'}$${Math.abs(totalProfit).toFixed(2)}`;
            profitEl.className = "stat-value " + (totalProfit >= 0 ? 'up' : 'down');
            if(totalTrades === 0) profitEl.className = "stat-value neutral";
        }

        tickerInput.addEventListener('input', function() {
            clearTimeout(searchTimeout);
            const query = this.value.trim();
            if (!query) { autocompleteList.style.display = 'none'; return; }
            
            searchTimeout = setTimeout(async () => {
                try {
                    const response = await fetch(`/api/search?q=${encodeURIComponent(query)}`);
                    const results = await response.json();
                    autocompleteList.innerHTML = '';
                    
                    if (results.length > 0) {
                        autocompleteList.style.display = 'block';
                        results.forEach(item => {
                            const div = document.createElement('div');
                            div.innerHTML = `<span class="symbol-text">${item.symbol}</span> <span class="name-text">${item.name}</span>`;
                            div.addEventListener('click', () => {
                                tickerInput.value = item.symbol;
                                currentTrackingAsset = item.symbol;
                                autocompleteList.style.display = 'none';
                                priceDisplay.innerText = "Loading...";
                                priceDisplay.className = "price neutral";
                                switchAsset(); // clears old data, resets sim, and resets the camera once new data arrives
                            });
                            autocompleteList.appendChild(div);
                        });
                    } else { autocompleteList.style.display = 'none'; }
                } catch (err) { console.error(err); }
            }, 300);
        });

        document.addEventListener('click', function(e) {
            if (e.target !== tickerInput && e.target !== autocompleteList) autocompleteList.style.display = 'none';
        });

        // True when the freshly fetched candles are identical to what the chart already shows
        function isSameData(a, b) {
            if (!a || !b || a.length !== b.length || a.length === 0) return false;
            const n = a.length;
            const checks = [0, Math.floor(n / 2), n - 2, n - 1];
            for (const i of checks) {
                if (i < 0 || i >= n) continue;
                const x = a[i], y = b[i];
                if (x.time !== y.time || x.open !== y.open || x.high !== y.high || x.low !== y.low || x.close !== y.close) return false;
            }
            return true;
        }

        async function fetchChartData(forceZoomReset = false) {
            if (!chart) return;
            if (forceZoomReset) needsReset = true;

            const keyNow = () => `${currentTrackingAsset}|${tfNum.value}|${tfUnit.value}|${candleInterval.value}`;
            const key = keyNow();
            
            errorLog.innerText = "";
            try {
                const response = await fetch(`/api/ohlc?ticker=${encodeURIComponent(currentTrackingAsset)}&num=${tfNum.value}&unit=${tfUnit.value}&interval=${candleInterval.value}`);
                const result = await response.json();

                // Ignore responses for an asset/setting you've already switched away from
                if (key !== keyNow()) return;
                
                if (result.success === false) {
                    errorLog.innerText = "API Error: " + result.error;
                    candlestickSeries.setData([]);
                    return;
                }
                
                const data = result.data;
                if (data.length === 0) return;

                // Nothing changed since the last refresh: don't touch the chart at all.
                // (Re-setting identical data was one of the triggers of the squashed-line glitch.)
                if (!needsReset && isSameData(data, lastFetchedData)) {
                    updatePriceText(data[data.length - 1].close);
                    return;
                }

                // Block bounds-clamping while the data swaps
                if (needsReset) isResettingZoom = true;

                lastFetchedData = data; 
                globalMinPrice = Math.min(...data.map(d => d.low));
                globalMaxPrice = Math.max(...data.map(d => d.high));
                maxLogical = data.length - 1;
                
                candlestickSeries.setData(data);
                updatePriceText(data[data.length - 1].close);
                if (isSimulating) runSimulation(lastFetchedData);
                
                if (needsReset) {
                    needsReset = false;
                    resetCamera();
                } else {
                    checkCameraBounds(); 
                }
            } catch (error) { console.error(error); }
        }

        function updatePriceText(price) {
            const oldPrice = parseFloat(priceDisplay.innerText.replace(/[^0-9.-]+/g,""));
            priceDisplay.innerText = "$" + price.toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 4});
            if (!isNaN(oldPrice)) priceDisplay.className = "price " + (price < oldPrice ? "down" : "up");
        }

        fetchChartData(true);
        setInterval(() => fetchChartData(false), 5000); 

        window.addEventListener('resize', () => {
            if (chart) chart.resize(container.offsetWidth, container.offsetHeight);
        });
    </script>
</body>
</html>
"""

@app.route("/")
def get_ui():
    # Returned as-is (no Jinja templating), so JS braces and backticks are never touched
    return HTML_CONTENT

# ------------------------------------------------------------
# Saved conditions (JSON files in ./savedConditions)
# ------------------------------------------------------------
def clean_name(name):
    # Remove characters that are not allowed in file names
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '', str(name)).strip().strip('.').strip()
    return name[:60].strip()

def is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)

def is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)

def valid_operand(o, allow_num):
    if not isinstance(o, dict): return False
    t = o.get('type')
    if t == 'num':
        return allow_num and is_num(o.get('value'))
    if t not in VALUE_TYPES: return False
    n = o.get('n')
    if not is_int(n) or n < 0 or n > 100000: return False
    if t == 'sma':
        p = o.get('period')
        if not is_int(p) or p < 1 or p > 100000: return False
    return True

def validate_clauses(clauses):
    if not isinstance(clauses, list) or len(clauses) == 0:
        return False
    for c in clauses:
        if not isinstance(c, dict): return False
        if c.get('op') not in ALLOWED_OPS: return False
        if not valid_operand(c.get('left'), False): return False
        if not valid_operand(c.get('right'), True): return False
    return True

# --- Old file format (variable keys like "sma20", "lowPivot0", "close1") -> new operand format ---
def migrate_operand(key):
    m = re.fullmatch(r'(open|high|low|close)(\d*)', key)
    if m: return {"type": m.group(1), "n": int(m.group(2) or 0)}
    m = re.fullmatch(r'sma(\d+)', key)
    if m: return {"type": "sma", "period": int(m.group(1)), "n": 0}
    m = re.fullmatch(r'(low|high)Pivot(\d+)', key)
    if m: return {"type": m.group(1) + "Pivot", "n": int(m.group(2))}
    if key in ('quickLow', 'quickHigh'): return {"type": key, "n": 0}
    return None

def migrate_clause(c):
    if not isinstance(c, dict) or isinstance(c.get('left'), dict):
        return c  # already in the new format
    left = migrate_operand(str(c.get('left')))
    if left is None: return None
    if c.get('rightType') == 'num':
        right = {"type": "num", "value": c.get('right')}
    else:
        if c.get('mult', 1) != 1: return None  # multipliers no longer exist
        right = migrate_operand(str(c.get('right')))
        if right is None: return None
    return {"left": left, "op": c.get('op'), "right": right}

def normalize_clauses(clauses):
    if not isinstance(clauses, list): return None
    out = [migrate_clause(c) for c in clauses]
    if any(c is None for c in out): return None
    return out

@app.route("/api/conditions")
def list_conditions():
    if not os.path.isdir(COND_DIR):
        return jsonify({"folderExists": False, "conditions": []})
    conditions = []
    for fname in sorted(os.listdir(COND_DIR)):
        if not fname.lower().endswith('.json'): continue
        try:
            with open(os.path.join(COND_DIR, fname), 'r', encoding='utf-8') as f:
                data = json.load(f)
            clauses = normalize_clauses(data.get('clauses'))
            if clauses is None or not validate_clauses(clauses): continue
            conditions.append({"name": fname[:-5], "clauses": clauses})  # name = file name
        except Exception:
            continue
    return jsonify({"folderExists": True, "conditions": conditions})

@app.route("/api/conditions/save", methods=["POST"])
def save_condition():
    if not os.path.isdir(COND_DIR):
        return jsonify({"success": False, "error": 'Folder "savedConditions" not found next to the python file. Create it first.'})
    body = request.get_json(silent=True) or {}
    name = clean_name(body.get('name', ''))
    clauses = body.get('clauses')
    if not name:
        return jsonify({"success": False, "error": "Invalid name (use letters, numbers, spaces, - and _)."})
    if not validate_clauses(clauses):
        return jsonify({"success": False, "error": "Invalid rules."})
    path = os.path.join(COND_DIR, name + ".json")
    if os.path.exists(path) and not body.get('overwrite'):
        return jsonify({"success": False, "exists": True})
    try:
        with open(path, 'w', encoding='utf-8') as f:
            json.dump({"name": name, "clauses": clauses}, f, indent=2, ensure_ascii=False)
        return jsonify({"success": True, "name": name})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})

@app.route("/api/search")
def search_ticker():
    query = request.args.get('q', '')
    if not query: return jsonify([])
    url = f"https://query2.finance.yahoo.com/v1/finance/search?q={query}&quotesCount=6&newsCount=0"
    headers = {'User-Agent': 'Mozilla/5.0'}
    try:
        resp = requests.get(url, headers=headers, timeout=5)
        data = resp.json()
        quotes = data.get('quotes', [])
        results = [{'symbol': q['symbol'], 'name': q.get('shortname') or q.get('longname') or ''} for q in quotes if 'symbol' in q]
        return jsonify(results)
    except Exception as e:
        return jsonify([])

@app.route("/api/ohlc")
def get_ohlc():
    ticker = request.args.get('ticker', 'BTC-USD')
    unit = request.args.get('unit', 'h')
    num_str = request.args.get('num', '2')
    interval = request.args.get('interval', '1m')
    
    delta = None
    days_requested = float('inf')
    
    if unit != 'max':
        try:
            num = int(num_str)
            if unit == 'h': delta = datetime.timedelta(hours=num)
            elif unit == 'd': delta = datetime.timedelta(days=num)
            elif unit == 'w': delta = datetime.timedelta(weeks=num)
            elif unit == 'mo': delta = datetime.timedelta(days=num * 30)
            elif unit == 'y': delta = datetime.timedelta(days=num * 365)
            days_requested = delta.total_seconds() / 86400
        except:
            delta = datetime.timedelta(days=5)
            days_requested = 5

    if interval == '1m' and days_requested > 7: return jsonify({"success": False, "error": "Yahoo/Binance limits 1-minute candles to a maximum period of 7 days."})
    elif interval in ['5m', '15m'] and days_requested > 60: return jsonify({"success": False, "error": f"API limits {interval} candles to a maximum period of 60 days."})
    elif interval == '1h' and days_requested > 730: return jsonify({"success": False, "error": "API limits 1-hour candles to a maximum period of 2 years."})

    if days_requested <= 7: yf_period = '7d'
    elif days_requested <= 60: yf_period = '60d'
    elif days_requested <= 365: yf_period = '1y'
    elif days_requested <= 730: yf_period = '2y'
    elif days_requested <= 3650: yf_period = '10y'
    else: yf_period = 'max'

    try:
        if ticker.endswith('-USD') and interval == '1m':
            binance_sym = ticker.replace('-USD', 'USDT')
            limit = min(1000, int(delta.total_seconds() / 60) + 5) if delta else 1000
            url = f"https://api.binance.com/api/v3/klines?symbol={binance_sym}&interval=1m&limit={limit}"
            try:
                resp = requests.get(url, timeout=3)
                if resp.status_code == 200:
                    data = resp.json()
                    records = [{'time': int(row[0]) // 1000, 'open': float(row[1]), 'high': float(row[2]), 'low': float(row[3]), 'close': float(row[4])} for row in data]
                    return jsonify({"success": True, "data": records})
            except Exception:
                pass 

        df = yf.Ticker(ticker).history(period=yf_period, interval=interval)
        if df.empty: return jsonify({"success": False, "error": f"No data found for {ticker} using a {interval} candle size."})

        df = df[['Open', 'High', 'Low', 'Close']].dropna()
        df['High'] = df[['Open', 'High', 'Low', 'Close']].max(axis=1)
        df['Low'] = df[['Open', 'High', 'Low', 'Close']].min(axis=1)
        df = df[~df.index.duplicated(keep='last')]
        df = df.sort_index()

        if delta is not None:
            if df.index.tz is None: df.index = df.index.tz_localize('UTC')
            else: df.index = df.index.tz_convert('UTC')
            start_time = pd.Timestamp.utcnow() - pd.Timedelta(seconds=delta.total_seconds())
            df = df[df.index >= start_time]

        df['time'] = df.index.map(lambda x: int(x.timestamp()))
        records = df[['time', 'Open', 'High', 'Low', 'Close']].rename(columns={'Open': 'open', 'High': 'high', 'Low': 'low', 'Close': 'close'}).to_dict('records')
        
        return jsonify({"success": True, "data": records})
        
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})

def open_browser():
    time.sleep(1.5)
    webbrowser.open("http://127.0.0.1:5000")

if __name__ == '__main__':
    threading.Thread(target=open_browser).start()
    app.run(port=5000, debug=False, threaded=True)