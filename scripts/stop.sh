#!/bin/bash
# Stops the website and backend. The database keeps running (it is tiny); data is never touched.
pkill -f "next start" ; pkill -f "runserver 8000"; echo stopped
