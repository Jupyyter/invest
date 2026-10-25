import yfinance as yf
import pandas as pd
import requests
import datetime
import os
import re
import json
import glob
from flask import Flask, jsonify, request
import threading
import webbrowser
import time

app = Flask(__name__)

# Folders for saved data and conditions
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
COND_DIR = os.path.join(BASE_DIR, "savedConditions")
SAVED_DATA_DIR = os.path.join(BASE_DIR, "savedData")

for directory in [COND_DIR, SAVED_DATA_DIR]:
    if not os.path.exists(directory):
        os.makedirs(directory)

# Updated allowed types to include 'avg'
VALUE_TYPES = {"open", "high", "low", "close", "lowPivot", "highPivot", "quickLow", "quickHigh", "avg"}
ALLOWED_OPS = {">", "<", ">=", "<=", "==", "!="}

HTML_CONTENT = r"""
<!DOCTYPE html>
<html>
<head>
    <title>Advanced Strategy Simulator & 2D Chart</title>
    <script src="https://unpkg.com/lightweight-charts@5.2.1/dist/lightweight-charts.standalone.production.js"></script>
    <script src="https://cdn.jsdelivr.net/npm/flatpickr"></script>
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/flatpickr/dist/flatpickr.min.css">
    <link rel="stylesheet" type="text/css" href="https://npmcdn.com/flatpickr/dist/themes/dark.css">
    <style>
        body { font-family: Arial, sans-serif; text-align: center; margin-top: 20px; background-color: #131722; color: white; margin-bottom: 20px; overflow-x: hidden; }
        
        .controls { margin-bottom: 15px; display: flex; justify-content: center; align-items: center; gap: 15px; flex-wrap: wrap; }
        
        .search-container { position: relative; width: 220px; text-align: left; }
        #ticker-input { width: 100%; padding: 10px; font-size: 15px; border-radius: 5px; background: #2B2B43; color: white; border: 1px solid #434651; outline: none; box-sizing: border-box; }
        #ticker-input:focus { border-color: #26a69a; }
        
        .autocomplete-items { position: absolute; border: 1px solid #434651; border-top: none; z-index: 99; top: 100%; left: 0; right: 0; background-color: #2B2B43; max-height: 250px; overflow-y: auto; border-radius: 0 0 5px 5px; box-shadow: 0 4px 12px rgba(0,0,0,0.5); display: none; }
        .autocomplete-items div { padding: 10px; cursor: pointer; border-bottom: 1px solid #131722; display: flex; justify-content: space-between; align-items: center; }
        .autocomplete-items div:hover { background-color: #434651; }
        .symbol-text { font-weight: bold; color: #26a69a; font-size: 1em; }
        .name-text { font-size: 0.8em; color: #a3a6af; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 65%; text-align: right;}

        .tf-group { display: flex; align-items: center; background: #2B2B43; padding: 5px 10px; border-radius: 5px; border: 1px solid #434651; gap: 8px;}
        .tf-label { color: #a3a6af; font-size: 12px; font-weight: bold; letter-spacing: 0.5px; margin-right: 2px;}
        
        #period-type, #period-val-day, #period-val-week, #period-val-month, #period-val-year, #candle-num, #candle-unit, #invest-amount, #polygon-key { padding: 6px; border-radius: 4px; border: 1px solid #434651; background: #131722; color: white; font-size: 15px; outline: none; cursor: pointer;}
        #candle-num, #invest-amount, #period-val-year, #period-val-day, #period-val-week, #period-val-month { text-align: center; }
        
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

        #builder-panel { display: none; flex-direction: column; align-items: stretch; width: 95%; max-width: 1300px; margin: 0 auto 15px auto; gap: 15px; text-align: left; }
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
        
        #chart-wrapper { 
            width: 95%; margin: 0 auto; position: relative; padding: 4px; background: #2B2B43;
            border: 2px solid #2962FF; border-radius: 8px; box-shadow: 0px 0px 20px rgba(41, 98, 255, 0.2);
        }
        #chart-container { width: 100%; height: 65vh; background: #131722; border-radius: 4px; cursor: grab; overflow: hidden; }
        #chart-container:active { cursor: grabbing; }
        
        #recenter-btn { position: absolute; bottom: 25px; left: 25px; z-index: 100; padding: 8px 15px; background: rgba(43, 43, 67, 0.9); border: 1px solid #434651; color: white; border-radius: 4px; cursor: pointer; font-size: 12px; display: none; font-weight: bold;}
        #recenter-btn:hover { background: #2962FF; }

        #error-log { margin-top: 15px; font-family: monospace; font-weight: bold; font-size: 1.1em; display: flex; align-items: center; justify-content: center; gap: 10px; min-height: 25px;}
    </style>
</head>
<body>
    <h1>Advanced Pivot Algorithm Simulator</h1>
    
    <div class="controls">
        <div class="search-container">
            <input type="text" id="ticker-input" placeholder="Search (BTC, AAPL)..." autocomplete="off">
            <div id="autocomplete-list" class="autocomplete-items"></div>
        </div>
        
        <div class="tf-group">
            <span class="tf-label">PERIOD:</span>
            <select id="period-type">
                <option value="day">Day</option>
                <option value="week">Week</option>
                <option value="month">Month</option>
                <option value="year">Year</option>
                <option value="all" selected>All Time</option>
            </select>
            <input type="text" id="period-val-day" placeholder="DD/MM/YY" style="display:none; width: 85px;">
            <input type="text" id="period-val-week" placeholder="DD/MM/YY" title="Pick any day in the week" style="display:none; width: 85px;">
            <input type="text" id="period-val-month" placeholder="MM/YY" style="display:none; width: 75px;">
            <input type="number" id="period-val-year" placeholder="YYYY" min="1900" max="2100" style="display:none; width: 65px;">
        </div>
        
        <div class="tf-group">
            <span class="tf-label">CANDLE:</span>
            <input type="number" id="candle-num" value="5" min="1" style="width: 50px;">
            <select id="candle-unit">
                <option value="m">Min</option>
                <option value="h">Hour</option>
                <option value="d" selected>Day</option>
            </select>
        </div>
        
        <div class="price-container">
            Price: <span class="price neutral" id="price-display">Loading...</span>
        </div>
    </div>
    
    <div class="controls">
        <div class="tf-group">
            <span class="tf-label">POLYGON API KEY:</span>
            <input type="password" id="polygon-key" placeholder="Paste key here..." style="width: 140px; cursor: text;" title="Needed for downloading historical minute stock data">
        </div>

        <button id="builder-toggle">Conditions &#9662;</button>
        
        <div class="sim-controls-group">
            <span class="tf-label">INVEST:</span>
            <span style="color: #26a69a; font-weight: bold;">$</span>
            <input type="number" id="invest-amount" value="100" min="1">
            <button id="sim-btn">Simulate Strategy</button>
            <button id="val-btn" style="padding: 8px 15px; font-size: 14px; border-radius: 4px; background: #9c27b0; color: white; border: none; cursor: pointer; font-weight: bold; transition: 0.2s;">Show Extremes (Val)</button>
        </div>
    </div>

    <div id="builder-panel">
        <div class="panel-col">
            <h3>Create condition</h3>
            <div class="hint">
                A condition is a list of rules; all rules must be true (AND). Nothing is saved until you press Save.<br>
                Multiply values instantly using the <b>× [Multiplier]</b> box (e.g. type 0.7 to check for 70%).<br>
                <em>Note: "Avg" always averages from the present moment (no offset).</em>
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
        
        const periodType = document.getElementById('period-type');
        const periodValDay = document.getElementById('period-val-day');
        const periodValWeek = document.getElementById('period-val-week');
        const periodValMonth = document.getElementById('period-val-month');
        const periodValYear = document.getElementById('period-val-year');
        
        const candleNum = document.getElementById('candle-num');
        const candleUnit = document.getElementById('candle-unit');
        
        const simBtn = document.getElementById('sim-btn');
        const simStatsWrapper = document.getElementById('sim-stats-wrapper');
        const simSubtitle = document.getElementById('sim-subtitle');
        const investInput = document.getElementById('invest-amount');
        const recenterBtn = document.getElementById('recenter-btn');
        const valBtn = document.getElementById('val-btn');
        const polygonKeyInput = document.getElementById('polygon-key');
        
        // Load API Key from local browser memory
        polygonKeyInput.value = localStorage.getItem('polygonApiKey') || '';
        polygonKeyInput.addEventListener('input', (e) => {
            localStorage.setItem('polygonApiKey', e.target.value.trim());
        });
        
        let chart = null;
        let candlestickSeries = null;
        let zigzagSeries = null;
        let markersPlugin = null;
        
        let currentTrackingAsset = "BTC-USD";
        let searchTimeout = null;
        
        let isSimulating = false;
        let showExtremesValidation = false;
        let lastFetchedData = []; 
        let isResettingZoom = false;
        let needsReset = false;   
        let resetTimer = null;
        let pauseAutoRefresh = false; 

        const USE_PIVOT_LAYER_FOR_CONDITIONS = true;
        let globalMinPrice = 0;
        let globalMaxPrice = 0;
        let maxLogical = 0;

        tickerInput.value = currentTrackingAsset;

        flatpickr("#period-val-day", { dateFormat: "d/m/y", defaultDate: "today", onChange: switchAsset });
        flatpickr("#period-val-week", { dateFormat: "d/m/y", defaultDate: "today", onChange: switchAsset });
        flatpickr("#period-val-month", { dateFormat: "m/y", defaultDate: "today", onChange: switchAsset });
        
        const now = new Date();
        periodValYear.value = now.getFullYear();

        function updatePeriodInputs() {
            periodValDay.style.display = 'none';
            periodValWeek.style.display = 'none';
            periodValMonth.style.display = 'none';
            periodValYear.style.display = 'none';
            
            const v = periodType.value;
            if (v === 'day') periodValDay.style.display = 'inline-block';
            else if (v === 'week') periodValWeek.style.display = 'inline-block';
            else if (v === 'month') periodValMonth.style.display = 'inline-block';
            else if (v === 'year') periodValYear.style.display = 'inline-block';
        }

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
                handleScroll: { mouseWheel: false, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: true },
                handleScale: { 
                    axisPressedMouseMove: { price: false, time: false }, 
                    axisDoubleClickReset: { price: false, time: false }, 
                    mouseWheel: false, 
                    pinch: false 
                }
            });
            
            candlestickSeries = chart.addSeries(LightweightCharts.CandlestickSeries, {
                upColor: '#26a69a', downColor: '#ef5350', borderVisible: false,
                wickUpColor: '#26a69a', wickDownColor: '#ef5350',
            });
            
            zigzagSeries = chart.addSeries(LightweightCharts.LineSeries, {
                color: '#FFFF00', lineWidth: 3, crosshairMarkerVisible: false, lastValueVisible: false, priceLineVisible: false
            });

            if (typeof LightweightCharts.createSeriesMarkers === 'function') {
                markersPlugin = LightweightCharts.createSeriesMarkers(candlestickSeries, []);
            }

            chart.timeScale().subscribeVisibleLogicalRangeChange(() => {
                if (!isResettingZoom && lastFetchedData.length > 0) recenterBtn.style.display = "block";
                checkCameraBounds(); 
            });
        } catch (e) {
            errorLog.innerHTML = `<span style="color:#ff5252">Chart Library Error: ${e.message}</span>`;
            pauseAutoRefresh = true;
        }

        let cameraVersion = 0;

        function applyOverlays(zigzagPoints, markers) {
            const ts = chart.timeScale();
            const pScale = chart.priceScale('right');
            const savedX = ts.getVisibleLogicalRange();
            const savedY = pScale.getVisibleRange();
            const versionAtStart = cameraVersion;

            isClamping = true; 
            if (zigzagSeries) zigzagSeries.setData(zigzagPoints);
            setMarkersSafe(markers);

            const restore = () => {
                if (versionAtStart !== cameraVersion) return; 
                if (savedX) ts.setVisibleLogicalRange(savedX);
                if (savedY) pScale.setVisibleRange(savedY);
            };

            restore();
            requestAnimationFrame(() => {
                restore();
                requestAnimationFrame(() => { restore(); isClamping = false; });
            });
        }

        function setMarkersSafe(markers) {
            if (markersPlugin) markersPlugin.setMarkers(markers);
            else if (candlestickSeries && typeof candlestickSeries.setMarkers === 'function') candlestickSeries.setMarkers(markers);
        }

        let isClamping = false;
        function checkCameraBounds() {
            if (isResettingZoom || !lastFetchedData.length || isClamping) return;

            const paddingX = 10;
            let pricePadding = (globalMaxPrice - globalMinPrice) * 0.1;
            if (pricePadding === 0) pricePadding = globalMaxPrice * 0.01;
            const maxAllowedPrice = globalMaxPrice + pricePadding;
            const minAllowedPrice = globalMinPrice - pricePadding;
            const EPS_X = 0.05;                                        
            const EPS_Y = (maxAllowedPrice - minAllowedPrice) * 0.0005;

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

        document.addEventListener('mousemove', checkCameraBounds);
        document.addEventListener('mouseup', checkCameraBounds);
        container.addEventListener('touchmove', checkCameraBounds);
        container.addEventListener('touchend', checkCameraBounds);

        container.addEventListener('wheel', (event) => {
            event.preventDefault();
            if (!lastFetchedData.length || isClamping) return;
            if (event.buttons !== 0) return;
            
            const zoomIn = event.deltaY < 0;
            const zoomFactor = zoomIn ? 0.90 : 1.10; 
            
            const paddingX = 10;
            let pricePadding = (globalMaxPrice - globalMinPrice) * 0.1;
            if (pricePadding === 0) pricePadding = globalMaxPrice * 0.01;
            const maxAllowedPrice = globalMaxPrice + pricePadding;
            const minAllowedPrice = globalMinPrice - pricePadding;

            if (zoomIn) {
                const tr = chart.timeScale().getVisibleLogicalRange();
                const pr = chart.priceScale('right').getVisibleRange();
                const minYSpan = (maxAllowedPrice - minAllowedPrice) * 0.005;
                if (tr && (tr.to - tr.from) * zoomFactor < 10) return;
                if (pr && Math.abs(pr.to - pr.from) * zoomFactor < minYSpan) return;
            }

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

        function resetSimulation(keepValidation = false) {
            isSimulating = false;
            simBtn.innerText = "Simulate Strategy";
            simBtn.classList.remove("active");
            simStatsWrapper.style.display = "none";
            
            if (showExtremesValidation && keepValidation && lastFetchedData.length > 0) {
                runSimulation(lastFetchedData);
            } else {
                setMarkersSafe([]);
                if (zigzagSeries) zigzagSeries.setData([]);
            }
        }

        function switchAsset() {
            pauseAutoRefresh = false;
            errorLog.innerHTML = "";
            resetSimulation(false);
            if (candlestickSeries) candlestickSeries.setData([]);
            lastFetchedData = [];
            needsReset = true;
            fetchChartData(true);
        }

        periodType.addEventListener('change', () => { updatePeriodInputs(); switchAsset(); });
        periodValYear.addEventListener('change', switchAsset);
        candleNum.addEventListener('change', switchAsset);
        candleUnit.addEventListener('change', switchAsset);
        updatePeriodInputs();

        simBtn.addEventListener('click', () => {
            if (isSimulating) {
                resetSimulation(true);
            } else {
                isSimulating = true;
                simBtn.innerText = "Stop Sim";
                simBtn.classList.add("active");
                simStatsWrapper.style.display = "flex";
                runSimulation(lastFetchedData);
            }
        });
        
        valBtn.addEventListener('click', () => {
            showExtremesValidation = !showExtremesValidation;
            if (showExtremesValidation) {
                valBtn.style.background = '#e1bee7';
                valBtn.style.color = '#4a148c';
                valBtn.innerText = 'Hide Extremes';
            } else {
                valBtn.style.background = '#9c27b0';
                valBtn.style.color = 'white';
                valBtn.innerText = 'Show Extremes (Val)';
            }
            
            if (lastFetchedData.length > 0) {
                if (isSimulating || showExtremesValidation) {
                    runSimulation(lastFetchedData);
                } else {
                    setMarkersSafe([]);
                    if (zigzagSeries) zigzagSeries.setData([]);
                }
            }
        });

        investInput.addEventListener('input', () => {
            if (isSimulating && lastFetchedData.length > 0) runSimulation(lastFetchedData);
        });

        const OPERAND_TYPES = [
            ['close', 'Close'], ['open', 'Open'], ['high', 'High'], ['low', 'Low'],
            ['lowPivot', 'Local Low'], ['highPivot', 'Local High'],
            ['avg', 'Avg'],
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
            return { 
                left: { type: 'close', n: 0, mult: 1.0 }, 
                op: '>', 
                right: { type: 'avg', avgType: 'close', period: 20, n: 0, mult: 1.0 } 
            }; 
        }
        function cloneRules(rules) { return JSON.parse(JSON.stringify(rules)); }
        
        function operandText(o) {
            if (o.type === 'num') return String(o.value);
            
            let base = '';
            if (o.type === 'avg') {
                // Avg has no index representation since it's forced to present (0)
                base = 'Avg ' + (TYPE_LABELS[o.avgType] || o.avgType) + '(' + o.period + ')';
            } else {
                base = TYPE_LABELS[o.type] + '[' + o.n + ']';
            }
            
            if (o.mult !== undefined && o.mult !== 1) {
                base += ' × ' + o.mult;
            }
            return base;
        }
        
        function describeCondition(c) { return c.clauses.map(cl => operandText(cl.left) + ' ' + cl.op + ' ' + operandText(cl.right)).join('  AND  '); }
        function setMsg(el, text, ok) { el.innerText = text; el.className = 'msg ' + (ok ? 'ok' : 'err'); }
        
        function setOperandType(o, t) {
            Object.keys(o).forEach(k => delete o[k]);
            o.type = t;
            if (t === 'num') {
                o.value = 0;
            } else { 
                o.n = 0; 
                o.mult = 1.0;
                if (t === 'avg') {
                    o.period = 4;
                    o.avgType = 'close';
                }
            }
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
        function bracket(text) { const s = document.createElement('span'); s.className = 'bracket'; s.textContent = text; return s; }
        
        function operandEditor(o, allowNum, rerender) {
            const wrap = document.createElement('div');
            wrap.className = 'operand';
            const pairs = (allowNum ? [['num', 'Number']] : []).concat(OPERAND_TYPES);
            wrap.appendChild(makeSelect(pairs, o.type, t => { setOperandType(o, t); rerender(); }));

            if (o.type === 'num') {
                wrap.appendChild(makeInput(o.value, false, v => { o.value = v; }));
            } else {
                if (o.type === 'avg') {
                    const avgSourcePairs = [
                        ['close', 'Close'], ['open', 'Open'], ['high', 'High'], ['low', 'Low'],
                        ['lowPivot', 'Local Low'], ['highPivot', 'Local High'],
                        ['quickLow', 'Quick Low'], ['quickHigh', 'Quick High']
                    ];
                    if (!o.avgType) o.avgType = 'close';
                    wrap.appendChild(makeSelect(avgSourcePairs, o.avgType, v => { o.avgType = v; rerender(); }));
                    
                    const p = makeInput(o.period, true, v => { o.period = v; });
                    wrap.appendChild(bracket('(')); wrap.appendChild(p); wrap.appendChild(bracket(')'));
                }
                
                // ONLY SHOW THE OFFSET / INDEX BOX IF NOT "AVG"
                if (o.type !== 'avg') {
                    const idx = makeInput(o.n, true, v => { o.n = v; });
                    wrap.appendChild(bracket('[')); wrap.appendChild(idx); wrap.appendChild(bracket(']'));
                } else {
                    o.n = 0; // Force n to 0 for averages
                }
                
                wrap.appendChild(bracket(' ×'));
                const multVal = typeof o.mult === 'number' ? o.mult : 1.0;
                const mInput = makeInput(multVal, false, v => { o.mult = v; });
                mInput.style.width = '55px';
                wrap.appendChild(mInput);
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
                        if (!Number.isInteger(o.n) || o.n < 0) return 'Index values must be whole numbers, 0 or higher.';
                        if (o.type === 'avg' && (!Number.isInteger(o.period) || o.period < 1)) return 'Period must be a whole number, 1 or higher.';
                        if (o.mult !== undefined && (typeof o.mult !== 'number' || isNaN(o.mult))) return 'Multiplier must be a valid number.';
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
            } catch (err) { return { success: false, error: 'Could not reach the server.' }; }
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
            } else { setMsg(builderMsg, result.error || 'Could not save.', false); }
        }

        function renderSavedList(folderExists) {
            savedList.innerHTML = '';
            if (folderExists === false) {
                const warn = document.createElement('div'); warn.className = 'hint'; warn.style.color = '#ff5252';
                warn.textContent = 'Folder "savedConditions" not found. Create it next to the python file, then press Refresh.';
                savedList.appendChild(warn); return;
            }
            if (savedConditions.length === 0) {
                const empty = document.createElement('div'); empty.className = 'hint'; empty.textContent = 'No saved conditions yet.';
                savedList.appendChild(empty); return;
            }

            savedConditions.forEach(c => {
                const item = document.createElement('div'); item.className = 'saved-item';
                const head = document.createElement('div'); head.className = 'saved-head';

                const cb = document.createElement('input'); cb.type = 'checkbox'; cb.checked = activeNames.has(c.name);
                cb.addEventListener('change', () => {
                    if (cb.checked) activeNames.add(c.name); else activeNames.delete(c.name);
                    if (isSimulating && lastFetchedData.length > 0) runSimulation(lastFetchedData);
                });
                head.appendChild(cb);

                const info = document.createElement('div'); info.className = 'saved-info';
                const nm = document.createElement('div'); nm.className = 'saved-name'; nm.textContent = c.name;
                const ds = document.createElement('div'); ds.className = 'saved-desc'; ds.textContent = describeCondition(c);
                info.appendChild(nm); info.appendChild(ds); head.appendChild(info);

                const toggle = document.createElement('button'); toggle.className = 'small-btn'; toggle.textContent = 'View / Edit';
                head.appendChild(toggle); item.appendChild(head);

                const editor = document.createElement('div'); editor.className = 'saved-editor'; editor.style.display = 'none';
                item.appendChild(editor);

                let draft = null;
                function buildEditor() {
                    editor.innerHTML = '';
                    const box = document.createElement('div'); renderRules(box, draft); editor.appendChild(box);
                    const btns = document.createElement('div'); btns.className = 'row-btns';
                    const addBtn = document.createElement('button'); addBtn.className = 'small-btn'; addBtn.textContent = '+ Add rule';
                    addBtn.addEventListener('click', () => { draft.push(newRule()); renderRules(box, draft); });
                    const saveBtn = document.createElement('button'); saveBtn.className = 'small-btn save-btn'; saveBtn.textContent = 'Save changes';
                    btns.appendChild(addBtn); btns.appendChild(saveBtn); editor.appendChild(btns);
                    
                    const msg = document.createElement('div'); msg.className = 'msg'; editor.appendChild(msg);
                    saveBtn.addEventListener('click', async () => {
                        const err = validateRules(draft);
                        if (err) { setMsg(msg, err, false); return; }
                        const result = await postSave(c.name, draft, true);
                        if (result.success) {
                            c.clauses = cloneRules(draft); ds.textContent = describeCondition(c);
                            setMsg(msg, 'Changes saved to "' + c.name + '.json"', true);
                            if (isSimulating && activeNames.has(c.name) && lastFetchedData.length > 0) runSimulation(lastFetchedData);
                        } else { setMsg(msg, result.error || 'Could not save.', false); }
                    });
                }

                toggle.addEventListener('click', () => {
                    if (editor.style.display === 'none') { draft = cloneRules(c.clauses); buildEditor(); editor.style.display = 'block'; toggle.textContent = 'Close';
                    } else { editor.style.display = 'none'; toggle.textContent = 'View / Edit'; }
                });
                savedList.appendChild(item);
            });
        }

        async function loadSavedConditions() {
            try {
                const resp = await fetch('/api/conditions');
                const result = await resp.json();
                savedConditions = result.conditions || [];
                const existing = new Set(savedConditions.map(c => c.name));
                activeNames = new Set([...activeNames].filter(n => existing.has(n)));
                renderSavedList(result.folderExists);
                if (isSimulating && lastFetchedData.length > 0) runSimulation(lastFetchedData);
            } catch (err) { console.error(err); }
        }

        document.getElementById('add-rule-btn').addEventListener('click', () => { builderRules.push(newRule()); renderRules(rulesBox, builderRules); });
        document.getElementById('save-cond-btn').addEventListener('click', () => saveNewCondition(false));
        document.getElementById('refresh-cond-btn').addEventListener('click', loadSavedConditions);
        document.getElementById('builder-toggle').addEventListener('click', () => { builderPanel.style.display = (builderPanel.style.display === 'flex') ? 'none' : 'flex'; });

        builderRules.push(newRule());
        renderRules(rulesBox, builderRules);
        loadSavedConditions();

        function getActiveConditions() { return savedConditions.filter(c => activeNames.has(c.name)); }

        function buildAlignedZigzag(data, pivots) {
            const timeToIdx = new Map();
            for (let i = 0; i < data.length; i++) timeToIdx.set(data[i].time, i);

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
            for (let i = 0; i < data.length; i++) out[i] = { time: data[i].time }; 
            if (clean.length === 1) out[clean[0].idx] = { time: data[clean[0].idx].time, value: clean[0].price };
            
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
            if (!isSimulating && !showExtremesValidation) return;
            
            const activeConds = getActiveConditions();
            if (isSimulating) {
                if (activeConds.length === 0) {
                    simSubtitle.innerText = 'No condition selected: open "Conditions" and check at least one saved condition to enable BUYs.';
                } else {
                    simSubtitle.innerText = 'BUY when ALL of these are true: ' + activeConds.map(c => c.name).join(' + ') +
                        '. SELL on structural Quick High, or at TP (2R) / SL (below latest Local Low).';
                }
            }
            
            let totalTrades = 0, winningTrades = 0, totalProfit = 0;
            let markers = [];
            let arrExtreme = [], validIdx = [], pivotArr = [], lastPivotLow = -1, lastPivotHigh = -1;
            
            const investAmount = parseFloat(investInput.value) || 100;
            let inPosition = false, entryPrice = 0, stopLoss = 0, takeProfit = 0, unitsBought = 0;
            const qlArr = new Array(data.length).fill(0), qhArr = new Array(data.length).fill(0);

            const getPivot = (wantLow, k) => {
                const list = USE_PIVOT_LAYER_FOR_CONDITIONS ? pivotArr : validIdx;
                let count = 0;
                for (let q = list.length - 1; q >= 0; q--) {
                    const e = arrExtreme[list[q]];
                    if (e.isLow === wantLow) {
                        if (count === k) return e.price;
                        count++;
                    }
                }
                return undefined;
            };

            const valueOf = (o, i) => {
                const getBaseValue = (type, idxOffset) => {
                    const j = i - idxOffset;
                    switch (type) {
                        case 'open': case 'high': case 'low': case 'close': 
                            return j < 0 ? undefined : data[j][type];
                        case 'lowPivot': return getPivot(true, idxOffset);
                        case 'highPivot': return getPivot(false, idxOffset);
                        case 'quickLow': return j < 0 ? undefined : qlArr[j];
                        case 'quickHigh': return j < 0 ? undefined : qhArr[j];
                        default: return undefined;
                    }
                };

                let val;
                if (o.type === 'num') {
                    val = Number(o.value);
                } else if (o.type === 'avg') {
                    const p = Math.max(1, o.period | 0);
                    let sum = 0;
                    for (let k = 0; k < p; k++) {
                        // FOR AVG, Always start calculating from 0 (present)
                        const v = getBaseValue(o.avgType, k); 
                        if (v === undefined) { sum = undefined; break; }
                        sum += v;
                    }
                    if (sum !== undefined) val = sum / p;
                } else {
                    val = getBaseValue(o.type, o.n);
                }

                if (val !== undefined && o.mult !== undefined && o.mult !== 1) {
                    val *= o.mult;
                }
                return val;
            };

            const evalClause = (cl, i) => {
                const a = valueOf(cl.left, i), b = valueOf(cl.right, i);
                if (a === undefined || b === undefined || isNaN(a) || isNaN(b)) return false;
                const tol = 1e-9 * Math.max(1, Math.abs(a), Math.abs(b));
                switch (cl.op) {
                    case '>': return a > b; case '<': return a < b; case '>=': return a >= b;
                    case '<=': return a <= b; case '==': return Math.abs(a - b) <= tol; case '!=': return Math.abs(a - b) > tol;
                }
                return false;
            };

            for (let i = 3; i < data.length; i++) {
                const t0 = data[i], t1 = data[i-1], t2 = data[i-2], t3 = data[i-3], enoughB = i >= 4;
                const t4 = enoughB ? data[i-4] : null;

                const qlA = t2.low > t1.low && t1.low <= t0.low && t3.low > t1.low && t1.high < t0.high;
                const qhA = t2.high < t1.high && t1.high >= t0.high && t3.high < t1.high && t1.low > t0.low;
                
                const noExtremA = !qlA && !qhA;
                const qlB = enoughB && noExtremA && (t3.low > t2.low && t2.low <= t1.low && t4.low > t2.low && t2.high >= t1.high && t2.low < t0.low);
                const qhB = enoughB && noExtremA && (t3.high < t2.high && t2.high >= t1.high && t4.high < t2.high && t2.low <= t1.low && t2.high > t0.high);
                
                const isQuickLow = qlA || qlB, isQuickHigh = qhA || qhB;
                qlArr[i] = isQuickLow ? 1 : 0; qhArr[i] = isQuickHigh ? 1 : 0;

                if (isQuickLow || isQuickHigh) {
                    const isLow = isQuickLow;
                    const extTime = isLow ? (qlA ? t1.time : t2.time) : (qhA ? t1.time : t2.time);
                    const extPrice = isLow ? (qlA ? t1.low : t2.low) : (qhA ? t1.high : t2.high);
                    
                    const extObj = { time: extTime, price: extPrice, isLow: isLow, isFalse: false };
                    const currentIdx = arrExtreme.length; arrExtreme.push(extObj);
                    
                    if (validIdx.length === 0) validIdx.push(currentIdx);
                    else {
                        const lastValidIdx = validIdx[validIdx.length - 1], lastValidExt = arrExtreme[lastValidIdx];
                        if (isLow !== lastValidExt.isLow) validIdx.push(currentIdx);
                        else {
                            const keepNew = isLow ? (extPrice < lastValidExt.price) : (extPrice > lastValidExt.price);
                            if (keepNew) { lastValidExt.isFalse = true; validIdx[validIdx.length - 1] = currentIdx; }
                            else extObj.isFalse = true;
                        }
                    }
                }

                if (pivotArr.length > 0) {
                    pivotArr = pivotArr.filter(pi => !arrExtreme[pi].isFalse);
                    lastPivotLow = -1; lastPivotHigh = -1;
                    for (const pi of pivotArr) { if (arrExtreme[pi].isLow) lastPivotLow = pi; else lastPivotHigh = pi; }
                }

                if (isQuickLow || isQuickHigh) {
                    const newIdx = arrExtreme.length - 1, ne = arrExtreme[newIdx];
                    if (!ne.isFalse) {
                        const pivCount = pivotArr.length;
                        if (pivCount <= 1) {
                            pivotArr.push(newIdx); if (ne.isLow) lastPivotLow = newIdx; else lastPivotHigh = newIdx;
                        } else {
                            const lastPivotArrIdx = pivotArr[pivCount - 1], lastIsLow = arrExtreme[lastPivotArrIdx].isLow;
                            if (!ne.isLow) {
                                const prevHighPrice = lastPivotHigh >= 0 ? arrExtreme[lastPivotHigh].price : null;
                                if (prevHighPrice === null || ne.price > prevHighPrice) {
                                    if (!lastIsLow && lastPivotHigh >= 0) {
                                        let bestLowIdx = -1, bestLowPrice = null;
                                        for (let j = lastPivotHigh + 1; j <= newIdx - 1; j++) {
                                            const x = arrExtreme[j];
                                            if (!x.isFalse && x.isLow) { if (bestLowPrice === null || x.price < bestLowPrice) { bestLowPrice = x.price; bestLowIdx = j; } }
                                        }
                                        if (bestLowIdx >= 0) { pivotArr.push(bestLowIdx); lastPivotLow = bestLowIdx; }
                                    }
                                    pivotArr.push(newIdx); lastPivotHigh = newIdx;
                                }
                            } else {
                                const prevLowPrice = lastPivotLow >= 0 ? arrExtreme[lastPivotLow].price : null;
                                if (prevLowPrice === null || ne.price < prevLowPrice) {
                                    if (lastIsLow && lastPivotLow >= 0) {
                                        let bestHighIdx = -1, bestHighPrice = null;
                                        for (let j = lastPivotLow + 1; j <= newIdx - 1; j++) {
                                            const x = arrExtreme[j];
                                            if (!x.isFalse && !x.isLow) { if (bestHighPrice === null || x.price > bestHighPrice) { bestHighPrice = x.price; bestHighIdx = j; } }
                                        }
                                        if (bestHighIdx >= 0) { pivotArr.push(bestHighIdx); lastPivotHigh = bestHighIdx; }
                                    }
                                    pivotArr.push(newIdx); lastPivotLow = newIdx;
                                }
                            }
                        }
                    }
                }
                
                if (isSimulating) {
                    if (inPosition) {
                        let sellPrice = 0, sellReason = "";
                        if (t0.low <= stopLoss) { sellPrice = stopLoss; sellReason = "SL"; }
                        else if (t0.high >= takeProfit) { sellPrice = takeProfit; sellReason = "TP"; }
                        else if (isQuickHigh) { sellPrice = t0.close; sellReason = "Struct"; }
                        
                        if (sellPrice > 0) {
                            const profit = (unitsBought * sellPrice) - investAmount;
                            totalTrades++; totalProfit += profit;
                            if (profit > 0) winningTrades++;
                            
                            const markerColor = profit >= 0 ? '#26a69a' : '#ef5350';
                            markers.push({ time: t0.time, position: 'aboveBar', color: markerColor, shape: 'arrowDown', text: `SELL ${sellReason} (${profit >= 0 ? '+' : ''}$${profit.toFixed(2)})` });
                            inPosition = false;
                        }
                    } 
                    else if (activeConds.length > 0 && activeConds.every(c => c.clauses.every(cl => evalClause(cl, i)))) {
                        entryPrice = t0.close; unitsBought = investAmount / entryPrice;
                        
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
            }

            if (showExtremesValidation) {
                for (let j = 0; j < arrExtreme.length; j++) {
                    let ext = arrExtreme[j];
                    let isLocal = pivotArr.includes(j);
                    
                    let color = ext.isLow ? '#2196F3' : '#FF9800'; 
                    let text = ext.isLow ? 'QL' : 'QH';
                    if (isLocal) {
                        color = '#FFD600'; 
                        text = ext.isLow ? 'Local Low' : 'Local High';
                    }

                    markers.push({
                        time: ext.time,
                        position: ext.isLow ? 'belowBar' : 'aboveBar',
                        color: color,
                        shape: ext.isLow ? 'arrowUp' : 'arrowDown',
                        text: text
                    });
                }
            }

            // Ensure markers are sorted by time, otherwise the chart plugin crashes
            markers.sort((a, b) => a.time - b.time);

            const pivots = pivotArr.map(pi => arrExtreme[pi]);
            const alignedZigzag = buildAlignedZigzag(data, pivots);
            
            applyOverlays(alignedZigzag, markers);

            if (isSimulating) {
                const winRate = totalTrades > 0 ? ((winningTrades / totalTrades) * 100).toFixed(1) : 0;
                document.getElementById('sim-trades').innerText = totalTrades;
                document.getElementById('sim-winrate').innerText = `${winRate}%`;
                
                const profitEl = document.getElementById('sim-profit');
                profitEl.innerText = `${totalProfit >= 0 ? '+' : '-'}$${Math.abs(totalProfit).toFixed(2)}`;
                profitEl.className = "stat-value " + (totalProfit >= 0 ? 'up' : 'down');
                if(totalTrades === 0) profitEl.className = "stat-value neutral";
            }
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
                                switchAsset(); 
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

        function getActivePeriodVal() {
            const v = periodType.value;
            if (v === 'day') return periodValDay.value;
            if (v === 'week') return periodValWeek.value;
            if (v === 'month') return periodValMonth.value;
            if (v === 'year') return periodValYear.value;
            return '';
        }

        async function fetchChartData(forceZoomReset = false) {
            if (!chart) return;
            if (forceZoomReset) needsReset = true;

            const pType = periodType.value;
            const pVal = getActivePeriodVal();
            const cNum = candleNum.value;
            const cUnit = candleUnit.value;

            const keyNow = () => `${currentTrackingAsset}|${pType}|${pVal}|${cNum}|${cUnit}`;
            const key = keyNow();
            
            try {
                const url = `/api/ohlc?ticker=${encodeURIComponent(currentTrackingAsset)}&period_type=${pType}&period_val=${encodeURIComponent(pVal)}&candle_num=${cNum}&candle_unit=${cUnit}`;
                const response = await fetch(url);
                const result = await response.json();

                if (key !== keyNow()) return;
                
                if (result.needs_download) {
                    pauseAutoRefresh = true; 
                    
                    if (!document.getElementById('inline-dl-btn')) {
                        errorLog.innerHTML = `
                            <span style="color: #FFEB3B;">${result.error}</span> 
                            <button id="inline-dl-btn" style="padding: 5px 12px; font-size: 13px; border-radius: 4px; background: #2962FF; color: white; border: none; cursor: pointer; font-weight: bold; transition: 0.2s;">
                                &#8681; Download Missing Data
                            </button>
                        `;
                        
                        document.getElementById('inline-dl-btn').addEventListener('click', async function() {
                            this.disabled = true;
                            this.innerText = "Downloading... (This may take a minute)";
                            this.style.background = "#434651";
                            
                            const polyKey = document.getElementById('polygon-key').value.trim();
                            const dlUrl = `/api/download_data?ticker=${encodeURIComponent(currentTrackingAsset)}&period_type=${pType}&period_val=${encodeURIComponent(pVal)}&polygon_key=${encodeURIComponent(polyKey)}`;
                            
                            try {
                                const dlRes = await fetch(dlUrl);
                                const dlResult = await dlRes.json();
                                
                                if (dlResult.success) {
                                    errorLog.innerHTML = `<span style="color: #26a69a;">Download complete! Processing chart...</span>`;
                                    pauseAutoRefresh = false; 
                                    fetchChartData(forceZoomReset);
                                } else {
                                    errorLog.innerHTML = `<span style="color: #ef5350;">Download Failed: ${dlResult.error}</span>`;
                                    pauseAutoRefresh = true; 
                                }
                            } catch (err) {
                                errorLog.innerHTML = `<span style="color: #ef5350;">Network Error during download.</span>`;
                                pauseAutoRefresh = true;
                            }
                        });
                    }
                    candlestickSeries.setData([]);
                    return;
                }

                if (result.success === false) {
                    pauseAutoRefresh = true; 
                    errorLog.innerHTML = `<span style="color:#ff5252">API Error: ${result.error}</span>`;
                    candlestickSeries.setData([]);
                    return;
                }
                
                errorLog.innerHTML = "";
                pauseAutoRefresh = false;

                const data = result.data;
                if (data.length === 0) return;

                if (!needsReset && isSameData(data, lastFetchedData)) {
                    updatePriceText(data[data.length - 1].close);
                    return;
                }

                if (needsReset) isResettingZoom = true;

                lastFetchedData = data; 
                globalMinPrice = Math.min(...data.map(d => d.low));
                globalMaxPrice = Math.max(...data.map(d => d.high));
                maxLogical = data.length - 1;
                
                candlestickSeries.setData(data);
                updatePriceText(data[data.length - 1].close);
                if (isSimulating || showExtremesValidation) runSimulation(lastFetchedData);
                
                if (needsReset) {
                    needsReset = false;
                    resetCamera();
                } else { checkCameraBounds(); }
            } catch (error) { console.error(error); }
        }

        function updatePriceText(price) {
            const oldPrice = parseFloat(priceDisplay.innerText.replace(/[^0-9.-]+/g,""));
            priceDisplay.innerText = "$" + price.toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 4});
            if (!isNaN(oldPrice)) priceDisplay.className = "price " + (price < oldPrice ? "down" : "up");
        }

        fetchChartData(true);
        setInterval(() => {
            if (!pauseAutoRefresh) fetchChartData(false);
        }, 5000); 

        window.addEventListener('resize', () => {
            if (chart) chart.resize(container.offsetWidth, container.offsetHeight);
        });
    </script>
</body>
</html>
"""

@app.route("/")
def get_ui():
    return HTML_CONTENT

def clean_name(name):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '', str(name)).strip().strip('.').strip()
    return name[:60].strip()

def is_int(x): return isinstance(x, int) and not isinstance(x, bool)
def is_num(x): return isinstance(x, (int, float)) and not isinstance(x, bool)

def valid_operand(o, allow_num):
    if not isinstance(o, dict): return False
    t = o.get('type')
    if t == 'num': return allow_num and is_num(o.get('value'))
    if t not in VALUE_TYPES: return False
    n = o.get('n', 0)
    if not is_int(n) or n < 0 or n > 100000: return False
    
    if t == 'avg':
        p = o.get('period')
        if not is_int(p) or p < 1 or p > 100000: return False
        if o.get('avgType') not in VALUE_TYPES or o.get('avgType') == 'avg': return False
        
    if 'mult' in o and not is_num(o.get('mult')): return False

    return True

def validate_clauses(clauses):
    if not isinstance(clauses, list) or len(clauses) == 0: return False
    for c in clauses:
        if not isinstance(c, dict): return False
        if c.get('op') not in ALLOWED_OPS: return False
        if not valid_operand(c.get('left'), False): return False
        if not valid_operand(c.get('right'), True): return False
    return True

def migrate_operand_dict(o):
    if not isinstance(o, dict): return o
    t = o.get('type')
    if t == 'sma':
        o['type'] = 'avg'
        o['avgType'] = 'close'
        o['n'] = 0
    elif t == 'avgLowPivot':
        o['type'] = 'avg'
        o['avgType'] = 'lowPivot'
        o['n'] = 0
    elif t == 'avgHighPivot':
        o['type'] = 'avg'
        o['avgType'] = 'highPivot'
        o['n'] = 0
    return o

def migrate_operand(key):
    m = re.fullmatch(r'(open|high|low|close)(\d*)', key)
    if m: return {"type": m.group(1), "n": int(m.group(2) or 0)}
    m = re.fullmatch(r'sma(\d+)', key)
    if m: return {"type": "avg", "avgType": "close", "period": int(m.group(1)), "n": 0}
    m = re.fullmatch(r'(low|high)Pivot(\d+)', key)
    if m: return {"type": m.group(1) + "Pivot", "n": int(m.group(2))}
    if key in ('quickLow', 'quickHigh'): return {"type": key, "n": 0}
    return None

def migrate_clause(c):
    if not isinstance(c, dict): return c 
    
    if isinstance(c.get('left'), dict):
        c['left'] = migrate_operand_dict(c.get('left'))
        if isinstance(c.get('right'), dict):
            c['right'] = migrate_operand_dict(c.get('right'))
        return c
        
    left = migrate_operand(str(c.get('left')))
    if left is None: return None
    
    if c.get('rightType') == 'num':
        right = {"type": "num", "value": c.get('right')}
    else:
        right = migrate_operand(str(c.get('right')))
        if right is None: return None
        mult_val = c.get('mult')
        if mult_val is not None:
            right['mult'] = mult_val
            
    return {"left": left, "op": c.get('op'), "right": right}

def normalize_clauses(clauses):
    if not isinstance(clauses, list): return None
    out = [migrate_clause(c) for c in clauses]
    if any(c is None for c in out): return None
    return out

@app.route("/api/conditions")
def list_conditions():
    if not os.path.isdir(COND_DIR): return jsonify({"folderExists": False, "conditions": []})
    conditions = []
    for fname in sorted(os.listdir(COND_DIR)):
        if not fname.lower().endswith('.json'): continue
        try:
            with open(os.path.join(COND_DIR, fname), 'r', encoding='utf-8') as f: data = json.load(f)
            clauses = normalize_clauses(data.get('clauses'))
            if clauses is None or not validate_clauses(clauses): continue
            conditions.append({"name": fname[:-5], "clauses": clauses})
        except Exception: continue
    return jsonify({"folderExists": True, "conditions": conditions})

@app.route("/api/conditions/save", methods=["POST"])
def save_condition():
    if not os.path.isdir(COND_DIR): return jsonify({"success": False, "error": 'Folder "savedConditions" not found next to the python file. Create it first.'})
    body = request.get_json(silent=True) or {}
    name = clean_name(body.get('name', ''))
    clauses = body.get('clauses')
    if not name: return jsonify({"success": False, "error": "Invalid name."})
    if not validate_clauses(clauses): return jsonify({"success": False, "error": "Invalid rules."})
    path = os.path.join(COND_DIR, name + ".json")
    if os.path.exists(path) and not body.get('overwrite'): return jsonify({"success": False, "exists": True})
    try:
        with open(path, 'w', encoding='utf-8') as f: json.dump({"name": name, "clauses": clauses}, f, indent=2, ensure_ascii=False)
        return jsonify({"success": True, "name": name})
    except Exception as e: return jsonify({"success": False, "error": str(e)})

@app.route("/api/search")
def search_ticker():
    query = request.args.get('q', '').upper()
    results = []
    
    if query:
        url = f"https://query2.finance.yahoo.com/v1/finance/search?q={query}&quotesCount=6&newsCount=0"
        headers = {'User-Agent': 'Mozilla/5.0'}
        try:
            resp = requests.get(url, headers=headers, timeout=5)
            data = resp.json()
            quotes = data.get('quotes', [])
            for q in quotes:
                if 'symbol' in q:
                    results.append({'symbol': q['symbol'], 'name': q.get('shortname') or q.get('longname') or ''})
        except Exception as e:
            pass
            
    return jsonify(results)

def parse_ddmmyy(period_type, period_val):
    start_date = None
    end_date = None
    if period_type == 'day' and period_val:
        start_date = datetime.datetime.strptime(period_val, '%d/%m/%y').replace(tzinfo=datetime.timezone.utc)
        end_date = start_date + datetime.timedelta(days=1)
    elif period_type == 'week' and period_val:
        base_date = datetime.datetime.strptime(period_val, '%d/%m/%y').replace(tzinfo=datetime.timezone.utc)
        start_date = base_date - datetime.timedelta(days=base_date.weekday()) 
        end_date = start_date + datetime.timedelta(days=7)
    elif period_type == 'month' and period_val:
        start_date = datetime.datetime.strptime(period_val, '%m/%y').replace(tzinfo=datetime.timezone.utc)
        if start_date.month == 12: end_date = datetime.datetime(start_date.year + 1, 1, 1, tzinfo=datetime.timezone.utc)
        else: end_date = datetime.datetime(start_date.year, start_date.month + 1, 1, tzinfo=datetime.timezone.utc)
    elif period_type == 'year' and period_val:
        year = int(period_val)
        start_date = datetime.datetime(year, 1, 1, tzinfo=datetime.timezone.utc)
        end_date = datetime.datetime(year + 1, 1, 1, tzinfo=datetime.timezone.utc)
        
    return pd.to_datetime(start_date, utc=True) if start_date else None, pd.to_datetime(end_date, utc=True) if end_date else None

@app.route("/api/download_data")
def download_data():
    ticker = request.args.get('ticker', 'BTC-USD')
    period_type = request.args.get('period_type', '')
    period_val = request.args.get('period_val', '')
    polygon_key = request.args.get('polygon_key', '')
    
    try:
        start_date, end_date = parse_ddmmyy(period_type, period_val)
        if not start_date or not end_date:
            return jsonify({"success": False, "error": "Invalid date given for downloading."})
            
        is_crypto = ticker.endswith('-USD')
        all_data = []

        if is_crypto:
            symbol = ticker.replace('-USD', 'USDT')
            url = "https://api.binance.com/api/v3/klines"
            
            start_ms = int(start_date.timestamp() * 1000)
            end_ms = int(end_date.timestamp() * 1000)
            current_start = start_ms
            
            while current_start < end_ms:
                params = { "symbol": symbol, "interval": "1m", "startTime": current_start, "endTime": end_ms, "limit": 1000 }
                resp = requests.get(url, params=params, timeout=10)
                if resp.status_code != 200:
                    return jsonify({"success": False, "error": "Failed to connect to Binance API."})
                
                data = resp.json()
                if not data: break
                    
                for row in data:
                    all_data.append([
                        pd.to_datetime(row[0], unit='ms', utc=True),
                        float(row[1]), float(row[2]), float(row[3]), float(row[4])
                    ])
                    
                current_start = data[-1][0] + 60000 
                time.sleep(0.05) 
                
            if not all_data:
                return jsonify({"success": False, "error": "No historical records were found on Binance for this period."})
                
        else:
            if not polygon_key:
                return jsonify({"success": False, "error": "Polygon API Key is required to download stock data. Please enter it above the chart."})
                
            start_str = start_date.strftime('%Y-%m-%d')
            end_str = end_date.strftime('%Y-%m-%d')
            
            url = f"https://api.polygon.io/v2/aggs/ticker/{ticker}/range/1/minute/{start_str}/{end_str}?adjusted=true&sort=asc&limit=50000&apiKey={polygon_key}"
            
            resp = requests.get(url, timeout=15)
            
            if resp.status_code == 429:
                return jsonify({"success": False, "error": "Polygon Free Tier limit reached (5 requests/min). Please wait 60 seconds."})
            elif resp.status_code in [401, 403]:
                return jsonify({"success": False, "error": "Invalid Polygon API Key or unauthorized access."})
            elif resp.status_code != 200:
                return jsonify({"success": False, "error": f"Polygon API Error: {resp.text}"})
                
            data = resp.json()
            results = data.get('results', [])
            
            if not results:
                return jsonify({"success": False, "error": "No historical records found on Polygon for this period (Market might be closed or outside subscription tier)."})
                
            for r in results:
                all_data.append([
                    pd.to_datetime(r['t'], unit='ms', utc=True),
                    float(r['o']), float(r['h']), float(r['l']), float(r['c'])
                ])

        df = pd.DataFrame(all_data, columns=['Date', 'Open', 'High', 'Low', 'Close'])
        df.set_index('Date', inplace=True)
        
        filename = f"{ticker}_{start_date.strftime('%Y-%m-%d')}_to_{end_date.strftime('%Y-%m-%d')}.csv"
        filepath = os.path.join(SAVED_DATA_DIR, filename)
        df.to_csv(filepath)
        
        return jsonify({"success": True})
        
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})

@app.route("/api/ohlc")
def get_ohlc():
    ticker = request.args.get('ticker', 'BTC-USD')
    period_type = request.args.get('period_type', 'all')
    period_val = request.args.get('period_val', '')
    candle_num_str = request.args.get('candle_num', '5')
    candle_unit = request.args.get('candle_unit', 'd')
    
    try:
        c_num = int(candle_num_str)
        if c_num < 1: c_num = 1
    except:
        c_num = 5

    try:
        start_date, end_date = parse_ddmmyy(period_type, period_val)
    except Exception:
        start_date, end_date = None, None

    try:
        df = pd.DataFrame()
        
        if os.path.exists(SAVED_DATA_DIR):
            files = glob.glob(os.path.join(SAVED_DATA_DIR, f"{ticker}_*.csv"))
            if files:
                dfs = []
                for f in files:
                    try:
                        df_temp = pd.read_csv(f)
                        df_temp['Date'] = pd.to_datetime(df_temp['Date'], utc=True)
                        df_temp.set_index('Date', inplace=True)
                        dfs.append(df_temp)
                    except: pass
                
                if dfs:
                    local_df = pd.concat(dfs)
                    local_df = local_df[~local_df.index.duplicated(keep='last')].sort_index()
                    
                    if start_date and end_date:
                        mask = (local_df.index >= start_date) & (local_df.index < end_date)
                        filtered = local_df.loc[mask]
                        if not filtered.empty:
                            df = filtered 
                            
        if df.empty:
            now = pd.Timestamp.utcnow()
            days_ago = (now - start_date).total_seconds() / 86400 if start_date else float('inf')

            if candle_unit == 'm':
                if c_num == 1: base_interval = '1m'
                elif c_num % 90 == 0: base_interval = '90m'
                elif c_num % 60 == 0: base_interval = '60m'
                elif c_num % 30 == 0: base_interval = '30m'
                elif c_num % 15 == 0: base_interval = '15m'
                elif c_num % 5 == 0: base_interval = '5m'
                elif c_num % 2 == 0: base_interval = '2m'
                else: base_interval = '1m'
            elif candle_unit == 'h': base_interval = '1h'
            else: base_interval = '1d'

            if base_interval == '1m' and days_ago > 7 and period_type != 'all':
                return jsonify({"success": False, "needs_download": True, "error": "Yahoo Finance limits 1-minute data to the last 7 days."})
            elif base_interval in ['2m','5m','15m','30m','90m'] and days_ago > 60 and period_type != 'all':
                return jsonify({"success": False, "needs_download": True, "error": f"Yahoo Finance limits {base_interval} data to the last 60 days."})
            elif base_interval in ['60m','1h'] and days_ago > 730 and period_type != 'all':
                return jsonify({"success": False, "needs_download": True, "error": "Yahoo Finance limits 1-hour data to the last 2 years."})

            if period_type == 'all':
                if candle_unit in ['m', 'h']:
                    return jsonify({"success": False, "error": "Cannot fetch all-time data with minute or hour candles. Switch to 'Day' instead."})
                base_interval = '1d'

            kwargs = {'interval': base_interval}
            if start_date and end_date:
                kwargs['start'] = start_date.strftime('%Y-%m-%d')
                kwargs['end'] = end_date.strftime('%Y-%m-%d')
            else:
                kwargs['period'] = 'max'

            df = yf.Ticker(ticker).history(**kwargs)
            if df.empty: return jsonify({"success": False, "error": f"No data found for {ticker} in this period."})
            
            df = df[['Open', 'High', 'Low', 'Close']].dropna()
            if df.index.tz is None: df.index = df.index.tz_localize('UTC')
            else: df.index = df.index.tz_convert('UTC')

        if df.empty: return jsonify({"success": False, "error": "Data was fetched but contained only NaNs."})
            
        df['High'] = df[['Open', 'High', 'Low', 'Close']].max(axis=1)
        df['Low'] = df[['Open', 'High', 'Low', 'Close']].min(axis=1)
        df = df[~df.index.duplicated(keep='last')]
        df = df.sort_index()

        freq = None
        if candle_unit == 'm': freq = f"{c_num}min"
        elif candle_unit == 'h': freq = f"{c_num}h"
        elif candle_unit == 'd': freq = f"{c_num}D"

        if freq:
            skip_resample = False
            try:
                if not df.empty and c_num == 1 and candle_unit == 'm' and (df.index[1] - df.index[0]).total_seconds() == 60: skip_resample = True
            except: pass
            
            if not skip_resample:
                df = df.resample(freq).agg({'Open': 'first', 'High': 'max', 'Low': 'min', 'Close': 'last'}).dropna()
                if df.empty: return jsonify({"success": False, "error": f"No data after mathematically resampling to {c_num}{candle_unit}."})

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